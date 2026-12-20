"""Tests unitaires d'ADB Toolkit : aucun appareil ni ADB requis."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import adb_toolkit as toolkit


class FakeResponse:
    """Reproduit le minimum utilisé par filename_from_response."""

    def __init__(self, header: str = "", url: str = "https://example.com/fichier.bin"):
        self.headers = {"Content-Disposition": header} if header else {}
        self._url = url

    def geturl(self) -> str:
        return self._url


class CleanPathTests(unittest.TestCase):
    def test_retire_les_guillemets_doubles(self):
        self.assertEqual(toolkit.clean_path('"C:\\Temp\\app.apk"'), Path("C:\\Temp\\app.apk"))

    def test_retire_les_guillemets_simples_et_les_espaces(self):
        self.assertEqual(toolkit.clean_path("  'C:\\Temp\\app.apk'  "), Path("C:\\Temp\\app.apk"))

    def test_conserve_un_chemin_sans_guillemets(self):
        self.assertEqual(toolkit.clean_path("C:\\Temp\\app.apk"), Path("C:\\Temp\\app.apk"))


class IsHttpUrlTests(unittest.TestCase):
    def test_accepte_http_et_https(self):
        for url in ("http://example.com", "https://example.com/a?b=1"):
            with self.subTest(url=url):
                self.assertTrue(toolkit.is_http_url(url))

    def test_refuse_les_autres_schemas_et_les_chaines_vides(self):
        for value in ("", "example.com", "ftp://example.com", "file:///tmp/a", "javascript:alert(1)"):
            with self.subTest(value=value):
                self.assertFalse(toolkit.is_http_url(value))


class UniquePathTests(unittest.TestCase):
    def test_ajoute_un_compteur_si_le_fichier_existe(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "app.apk").touch()
            self.assertEqual(toolkit.unique_path(base, "app.apk"), base / "app (1).apk")
            (base / "app (1).apk").touch()
            self.assertEqual(toolkit.unique_path(base, "app.apk"), base / "app (2).apk")

    def test_gere_un_nom_sans_extension(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "notes").touch()
            self.assertEqual(toolkit.unique_path(base, "notes"), base / "notes (1)")

    def test_retourne_le_nom_si_le_fichier_n_existe_pas(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            self.assertEqual(toolkit.unique_path(base, "libre.apk"), base / "libre.apk")


class FilenameFromResponseTests(unittest.TestCase):
    def test_utilise_content_disposition(self):
        response = FakeResponse('attachment; filename="mon-app.apk"')
        self.assertEqual(toolkit.filename_from_response(response, "https://example.com/dl"), "mon-app.apk")

    def test_decode_le_nom_utf8_du_content_disposition(self):
        response = FakeResponse("attachment; filename*=UTF-8''appli%20%C3%A9t%C3%A9.apk")
        self.assertEqual(toolkit.filename_from_response(response, "https://example.com/dl"), "appli été.apk")

    def test_utilise_le_nom_de_l_url_sinon(self):
        response = FakeResponse(url="https://example.com/dossier/outil.zip")
        self.assertEqual(toolkit.filename_from_response(response, "https://example.com/autre"), "outil.zip")

    def test_ajoute_apk_si_aucune_extension(self):
        response = FakeResponse(url="https://example.com/telechargement")
        self.assertEqual(
            toolkit.filename_from_response(response, "https://example.com/telechargement"),
            "telechargement.apk",
        )

    def test_remplace_les_caracteres_interdits(self):
        response = FakeResponse('attachment; filename="a:b*c?.apk"')
        self.assertEqual(toolkit.filename_from_response(response, "https://example.com/dl"), "a_b_c_.apk")

    def test_nom_de_secours_si_tout_est_vide(self):
        response = FakeResponse(header='attachment; filename="..."', url="https://example.com/")
        self.assertEqual(toolkit.filename_from_response(response, "https://example.com/"), "telechargement.apk")


class ConfigTests(unittest.TestCase):
    def test_config_absente_retourne_un_dictionnaire_vide(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(toolkit, "CONFIG_PATH", Path(folder) / "absent.json"):
                self.assertEqual(toolkit.load_config(), {})

    def test_sauvegarde_puis_relecture(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sous-dossier" / "config.json"
            with mock.patch.object(toolkit, "CONFIG_PATH", path):
                self.assertTrue(
                    toolkit.save_config({"apk_dir": "C:\\APK", "backup_dir": "D:\\Sauvegardes"})
                )
                self.assertEqual(
                    toolkit.load_config(),
                    {"apk_dir": "C:\\APK", "backup_dir": "D:\\Sauvegardes"},
                )

    def test_json_invalide_est_ignore(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text("{pas du json", encoding="utf-8")
            with mock.patch.object(toolkit, "CONFIG_PATH", path):
                self.assertEqual(toolkit.load_config(), {})

    def test_json_non_objet_est_ignore(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(["a", "b"]), encoding="utf-8")
            with mock.patch.object(toolkit, "CONFIG_PATH", path):
                self.assertEqual(toolkit.load_config(), {})


if __name__ == "__main__":
    unittest.main()
