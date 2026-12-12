"""Testes do dedup.py corrigido — só stdlib, arquivos temporários, sem rede."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dedup  # noqa: E402  (import sem efeito colateral: sem log em arquivo)

DEDUP = Path(__file__).resolve().parent.parent / "dedup.py"


def run_cli(cwd, *args):
    return subprocess.run([sys.executable, str(DEDUP), *args], cwd=cwd,
                          capture_output=True, text=True, timeout=60)


class TestDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lines_sem_saida_nao_trunca_entrada(self):
        f = self.dir / "lista.txt"
        f.write_text("a\nb\na\nc\nb\n", encoding="utf-8")
        r = run_cli(self.dir, "--no-backup", "lines", str(f))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(f.read_text(encoding="utf-8"), "a\nb\nc\n")

    def test_dry_run_todos_os_modos_nao_altera(self):
        txt = self.dir / "l.txt"; txt.write_text("x\nx\n", encoding="utf-8")
        csvf = self.dir / "d.csv"; csvf.write_text("id,nome\n1,a\n1,a\n", encoding="utf-8")
        js = self.dir / "d.json"; js.write_text('[{"id":1},{"id":1}]', encoding="utf-8")
        before = {p: p.read_bytes() for p in (txt, csvf, js)}
        for mode, f in (("lines", txt), ("csv", csvf), ("json", js)):
            r = run_cli(self.dir, "--dry-run", mode, str(f))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(f.read_bytes(), before[f], mode)
        # nenhum backup/relatório criado pelo dry-run
        self.assertEqual(list(self.dir.glob("*.bak_*")), [])

    def test_dry_run_files_nao_apaga_nem_gera_relatorio(self):
        (self.dir / "a.bin").write_bytes(b"mesmo-conteudo")
        (self.dir / "b.bin").write_bytes(b"mesmo-conteudo")
        r = run_cli(self.dir, "--dry-run", "files", str(self.dir), "--delete")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.dir / "a.bin").exists())
        self.assertTrue((self.dir / "b.bin").exists())
        self.assertEqual(list(self.dir.glob("dedup_report_*.json")), [])

    def test_trash_sem_send2trash_recusa_e_mantem_arquivo(self):
        f = self.dir / "x.bin"; f.write_bytes(b"dados")
        with mock.patch.object(dedup, "HAS_TRASH", False):
            self.assertFalse(dedup.Utils.safe_delete(f, use_trash=True))
        self.assertTrue(f.exists())

    def test_move_to_nao_sobrescreve_homonimo_e_preserva_subpasta(self):
        src = self.dir / "src"; (src / "sub1").mkdir(parents=True)
        (src / "sub2").mkdir()
        (src / "orig.bin").write_bytes(b"igual")
        (src / "sub1" / "dup.bin").write_bytes(b"igual")
        (src / "sub2" / "dup.bin").write_bytes(b"igual")
        dest = self.dir / "dest"
        (dest / "sub1").mkdir(parents=True)
        (dest / "sub1" / "dup.bin").write_bytes(b"pre-existente")
        r = run_cli(self.dir, "files", str(src), "--move-to", str(dest))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((dest / "sub1" / "dup.bin").read_bytes(), b"pre-existente")
        moved = sorted(p for p in dest.rglob("*.bin")
                       if p.read_bytes() == b"igual")
        self.assertEqual(len(moved), 2, list(dest.rglob("*")))

    def test_hash_pedido_nao_e_substituido(self):
        f = self.dir / "h.bin"; f.write_bytes(b"abc")
        import hashlib
        self.assertEqual(dedup.Utils.get_file_hash(f, algorithm="sha256"),
                         hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(dedup.Utils.get_file_hash(f, algorithm="md5"),
                         hashlib.md5(b"abc", usedforsecurity=False).hexdigest())
        if not _has_xxhash():
            with self.assertRaises(RuntimeError):
                dedup.Utils.get_file_hash(f, algorithm="xxh64")

    def test_files_equal_confirma_bytes(self):
        a = self.dir / "a"; b = self.dir / "b"; c = self.dir / "c"
        a.write_bytes(b"1234"); b.write_bytes(b"1234"); c.write_bytes(b"1235")
        self.assertTrue(dedup.Utils.files_equal(a, b))
        self.assertFalse(dedup.Utils.files_equal(a, c))

    def test_backup_sem_colisao(self):
        f = self.dir / "f.txt"; f.write_text("v1", encoding="utf-8")
        b1 = dedup.Utils.create_backup(f)
        b2 = dedup.Utils.create_backup(f)
        self.assertNotEqual(b1, b2)
        self.assertTrue(b1.exists() and b2.exists())

    def test_json_key_mantem_itens_sem_chave(self):
        f = self.dir / "u.json"
        f.write_text(json.dumps(
            [{"id": 1, "n": "a"}, {"n": "sem1"}, {"id": 1, "n": "dup"},
             {"n": "sem2"}, {"id": 2}]), encoding="utf-8")
        r = run_cli(self.dir, "--no-backup", "json", str(f), "--key", "id")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 4)
        self.assertEqual([d.get("n") for d in data if "id" not in d],
                         ["sem1", "sem2"])

    def test_relatorio_sem_caminhos_completos_por_padrao(self):
        src = self.dir / "src"; src.mkdir()
        (src / "a.bin").write_bytes(b"igual")
        (src / "b.bin").write_bytes(b"igual")
        r = run_cli(self.dir, "files", str(src))
        self.assertEqual(r.returncode, 0, r.stderr)
        reports = list(self.dir.glob("dedup_report_*.json"))
        self.assertEqual(len(reports), 1)
        text = reports[0].read_text(encoding="utf-8")
        self.assertNotIn(str(self.dir), text)


def _has_xxhash():
    try:
        import xxhash  # noqa: F401
        return True
    except ImportError:
        return False


if __name__ == "__main__":
    unittest.main()
