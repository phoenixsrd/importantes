"""Testes do musicscanner.py corrigido — stdlib, sem rede, sem dependências."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import musicscanner as ms  # noqa: E402 (import seguro sem tinytag/ytmusicapi)


class TestMusicScanner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_safe_url(self):
        self.assertEqual(ms.safe_url("https://music.youtube.com/watch?v=x"),
                         "https://music.youtube.com/watch?v=x")
        for bad in ("javascript:alert(1)", "data:text/html,x", "file:///etc/passwd",
                    "//evil.example/x", 'https://e.example/"onerror="x', None, 42):
            self.assertEqual(ms.safe_url(bad), "", bad)

    def test_relatorio_escapa_metadados_e_bloqueia_link_malicioso(self):
        scanner = object.__new__(ms.MusicScannerUltimate)
        payload = '<img src=x onerror="alert(1)">'
        musicas = [{
            "arquivo": 'a"><script>alert(2)</script>.mp3',
            "titulo_yt": payload, "artista_yt": "<b>artista</b>",
            "album_yt": payload, "link": "javascript:alert(3)",
            "thumb_yt": 'x" onerror="alert(4)', "duracao": "abc",
        }]
        out = self.dir / "rel.html"
        scanner._gerar_html(out, musicas, [], "20261212_000000")
        html_text = out.read_text(encoding="utf-8")
        self.assertNotIn(payload, html_text)
        self.assertNotIn("<script>alert(2)", html_text)
        self.assertNotIn("javascript:alert(3)", html_text)
        self.assertNotIn('onerror="alert(4)', html_text)
        self.assertIn("&lt;img", html_text)

    def test_cache_valida_campos_e_escreve_atomicamente(self):
        path = self.dir / "cache.json"
        cache = ms.Cache(path)
        cache.set("Artista - Título", {
            "link": "https://music.youtube.com/watch?v=abc",
            "titulo_yt": "T", "artista_yt": "A", "album_yt": None,
            "thumb_yt": "javascript:alert(1)", "campo_extra": "ignorado"})
        got = cache.get("artista - título")
        self.assertEqual(got["link"], "https://music.youtube.com/watch?v=abc")
        self.assertIsNone(got["thumb_yt"])  # esquema inválido removido
        self.assertNotIn("campo_extra", got)
        # arquivo é JSON válido e não sobrou temporário
        json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(list(self.dir.glob("*.tmp")), [])
        # cache adulterado na leitura: entradas inválidas são descartadas
        path.write_text(json.dumps({
            "k1": {"link": "javascript:x", "titulo_yt": 123},
            "k2": "não-é-dict",
            "k3": {"link": "https://ok.example/v", "titulo_yt": "ok"}}),
            encoding="utf-8")
        cache2 = ms.Cache(path)
        self.assertEqual(list(cache2.data), ["k3"])

    def test_cache_concorrente_nao_corrompe(self):
        path = self.dir / "cache.json"
        cache = ms.Cache(path)
        threads = [threading.Thread(
            target=lambda i=i: cache.set(f"termo {i}", {"link": f"https://e.example/{i}"}))
            for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 20)


if __name__ == "__main__":
    unittest.main()
