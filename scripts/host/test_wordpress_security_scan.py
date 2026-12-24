import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
import datetime
import hashlib
import subprocess
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "scanner", Path(__file__).with_name("wordpress-security-scan.py"))
scanner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scanner)


class ScanTests(unittest.TestCase):
    def test_backdoors_and_uploads_are_reported_without_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            uploads = root / "wp-content" / "uploads"
            uploads.mkdir(parents=True)
            (root / "plugin.php").write_bytes(b"<?php\nget_option('_pre_user_id');")
            (uploads / "shell.php").write_bytes(
                b'<?php $jar=$_COOKIE; $fn=$jar[x]; $run=$fn("",$jar[y]); $run();')
            result = scanner.scan_tree(root)
            rules = {item["rule"] for item in result["findings"]}
            self.assertEqual(rules, {"hidden-admin-backdoor", "cookie-code-loader",
                                     "executable-upload-review"})
            self.assertEqual(result["findings"][0]["line"], 2)
            self.assertFalse(result["errors"])

    def test_request_variadic_call_and_media_include_loaders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bootstrap.php").write_bytes(
                b"<?php\n\n$aa_bb = $_POST;\nif(isset($aa_bb['k1'])) {\n\t$fn = $aa_bb['k2'];\n"
                b"\t$args = $aa_bb['k3'];\n\t$fn(...$args);\n}/**\n * Bootstrap.\n */\n"
            )
            (root / "timezone_open-abc.php").write_bytes(b"<?php\ninclude '/var/www/html/wp-content/5253c952.png';\n")
            rules = {item["rule"] for item in scanner.scan_tree(root)["findings"]}
            self.assertIn("request-variadic-call", rules)
            self.assertIn("media-include-loader", rules)

    def test_cache_php_fake_cache_enabler_and_poisoned_hint_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            drop = root / "wp-content" / "cache" / "background-css" / "1" / "evil.example"
            drop.mkdir(parents=True)
            (drop / "thin.php").write_bytes(b"<?php echo 1;")
            (drop / "index.php").write_bytes(b"<?php // Silence is golden.")
            plugin = root / "wp-content" / "plugins" / "cache-enabler"
            plugin.mkdir(parents=True)
            (plugin / "cache-enabler.php").write_bytes(
                b"<?php\nadd_action('rest_api_init', function () {\n"
                b"  register_rest_route('ce/v1', '/sync', array());\n});\n")
            page = root / "wp-content" / "cache" / "wp-rocket" / "site" / "faqs"
            page.mkdir(parents=True)
            (page / "index-https.html").write_bytes(
                b'<link data-rocket-prefetch href="https://evil.example/thin.php?x=rel=stylesheet" '
                b'rel="dns-prefetch">')
            findings = scanner.scan_tree(root)["findings"]
            by_rule = {(item["rule"], item["path"]) for item in findings}
            self.assertIn(("executable-cache-review",
                           "wp-content/cache/background-css/1/evil.example/thin.php"), by_rule)
            self.assertIn(("fake-cache-enabler-rest",
                           "wp-content/plugins/cache-enabler/cache-enabler.php"), by_rule)
            self.assertIn(("poisoned-rocket-hint",
                           "wp-content/cache/wp-rocket/site/faqs/index-https.html"), by_rule)
            self.assertNotIn("wp-content/cache/background-css/1/evil.example/index.php",
                             {item["path"] for item in findings})

    def test_web_root_shell_and_rocket_php_sidecar_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for core in ("index.php", "wp-login.php", "wp-config.php", "xmlrpc.php", "wp-settings.php"):
                (root / core).write_bytes(b"<?php\n")
            (root / "wpr-7472fa8e2e4fcde3.php").write_bytes(b"<?php echo 1;")
            (root / "wpr-7472fa8e2e4fcde3.php.json").write_bytes(b"[]")
            (root / "wp-content").mkdir()
            (root / "wp-content" / "style.css.json").write_bytes(b"[]")
            by_rule = {(f["rule"], f["path"]) for f in scanner.scan_tree(root)["findings"]}
            self.assertEqual(by_rule, {("unexpected-root-php", "wpr-7472fa8e2e4fcde3.php"),
                                       ("rocket-php-sidecar", "wpr-7472fa8e2e4fcde3.php.json")})

    def test_ordinary_rocket_cache_and_hints_do_not_trigger(self):
        with tempfile.TemporaryDirectory() as directory:
            page = Path(directory) / "wp-content" / "cache" / "wp-rocket" / "site"
            page.mkdir(parents=True)
            (page / "index-https.html").write_bytes(
                b'<link href="https://fonts.googleapis.com" rel="preconnect">'
                b'<link rel="stylesheet" href="https://site/wp-content/themes/t/style.css">'
                b'<a href="https://site/wp-login.php?redirect=1">x</a>')
            (page / "style.css").write_bytes(b"body{background:url(a.png)}")
            self.assertEqual(scanner.scan_tree(directory)["findings"], [])

    def test_ordinary_variadic_calls_and_includes_do_not_trigger(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "normal.php").write_bytes(
                b"<?php\n$data = $_POST;\n$name = sanitize_text_field($data['name'] ?? '');\n"
                b"function sum(...$n) { return array_sum($n); }\n$total = sum(...$values);\n"
                b"include __DIR__ . '/template.php';\n$img = '/logo.png';\n"
            )
            (Path(directory) / "input.js").write_bytes(b"const icon = require('./icon.png');\n")
            self.assertEqual(scanner.scan_tree(directory)["findings"], [])

    def test_ordinary_php_and_cookie_access_do_not_trigger(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "normal.php").write_bytes(
                b"<?php $cookie = $_COOKIE['session']; echo htmlspecialchars($cookie);")
            result = scanner.scan_tree(directory)
            self.assertEqual(result["filesScanned"], 1)
            self.assertEqual(result["findings"], [])

    def test_scan_error_is_not_a_clean_result(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "large.php").write_bytes(b"x" * 32)
            with patch.object(scanner, "MAX_BYTES", 16):
                result = scanner.scan_tree(directory)
            self.assertEqual(result["filesScanned"], 0)
            self.assertEqual(len(result["errors"]), 1)
            with patch.object(scanner, "scan_fleet", return_value=[result]), \
                    patch("sys.argv", ["scanner", "--fleet"]), patch("builtins.print"):
                self.assertEqual(scanner.main(), 2)

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "Linux host scanner")
    def test_symlink_target_is_not_read(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / "secret.php"
            target.write_bytes(b"WORDPRESS_ADMIN_USER")
            (Path(directory) / "linked.php").symlink_to(target)
            result = scanner.scan_tree(directory)
            self.assertEqual(result["filesScanned"], 0)
            self.assertEqual([item["rule"] for item in result["findings"]], ["symlink-review"])

    def test_findings_require_review_exit_code(self):
        result = {"errors": [], "findings": [{"rule": "hidden-admin-backdoor"}]}
        with patch.object(scanner, "scan_fleet", return_value=[result]), \
                patch("sys.argv", ["scanner", "--fleet"]), patch("builtins.print"):
            self.assertEqual(scanner.main(), 1)

    def test_harmless_upload_indexes_do_not_hide_appended_injections(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            uploads = root / "wp-content" / "uploads"
            uploads.mkdir(parents=True)
            (uploads / "empty.php").write_bytes(b"")
            (uploads / "index.php").write_bytes(b"<?php\r\n// Silence is golden\r\n?>")
            (uploads / "injected.php").write_bytes(
                b"<?php eval/*j63cc*/($_POST['x']); ?><?php\n// Silence is golden.\n?>")
            result = scanner.scan_tree(root)
            self.assertEqual({item["path"] for item in result["findings"]},
                             {"wp-content/uploads/injected.php"})
            self.assertIn("commented-eval-loader",
                          {item["rule"] for item in result["findings"]})

    def test_php_disguised_as_media_is_scanned(self):
        with tempfile.TemporaryDirectory() as directory:
            uploads = Path(directory) / "wp-content" / "uploads"
            uploads.mkdir(parents=True)
            (uploads / "playlist.m3u8").write_bytes(
                b"<?php include base64_decode('c2hlbGwucGhw');")
            result = scanner.scan_tree(directory)
            self.assertEqual({item["rule"] for item in result["findings"]},
                             {"executable-upload-review", "encoded-include-loader"})

    def test_binary_short_tag_sequence_is_not_treated_as_php(self):
        with tempfile.TemporaryDirectory() as directory:
            uploads = Path(directory) / "wp-content" / "uploads"
            uploads.mkdir(parents=True)
            (uploads / "photo.jpg").write_bytes(b"\xff\xd8\xff\x00<?=\xa4\xa5\x00")
            result = scanner.scan_tree(directory)
            self.assertEqual(result["findings"], [])

    def test_commented_zip_callback_is_not_a_compressed_loader(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "zip.php").write_bytes(
                b"<?php $content = gzinflate($buffer);\n// eval('$result = callback();');")
            self.assertEqual(scanner.scan_tree(directory)["findings"], [])

    def test_obfuscated_core_index_requires_review_without_evaluating_php(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "index.php").write_bytes(
                b"<?php\n" + b"goto hidden_label; hidden_label: " * 20)
            (Path(directory) / "ordinary.php").write_bytes(b"<?php goto cleanup; cleanup: exit;")
            result = scanner.scan_tree(directory)
            self.assertEqual([(item["path"], item["rule"], item["line"])
                              for item in result["findings"]],
                             [("index.php", "obfuscated-control-flow-review", 2)])
            self.assertFalse(result["errors"])

    def test_confirmed_webshell_hash_catches_files_without_signature_patterns(self):
        with tempfile.TemporaryDirectory() as directory:
            content = b"<?php /* known standalone webshell fixture */"
            (Path(directory) / "helper.php").write_bytes(content)
            (Path(directory) / "different.php").write_bytes(content + b"\n")
            with patch.object(scanner, "KNOWN_WEBSHELL_HASHES",
                              {hashlib.sha256(content).hexdigest()}):
                result = scanner.scan_tree(directory)
            self.assertEqual([(item["path"], item["rule"]) for item in result["findings"]],
                             [("helper.php", "confirmed-webshell-hash")])

    def test_residual_dropper_families_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "wp-admin" / "css" / "colors" / "blue" / "blue"
            nested.mkdir(parents=True)
            (nested / "cache.php").write_bytes(b"<?php $d = base64_decode('eA=='); run($d);")
            (nested / ".htaccess").write_bytes(
                b"<FilesMatch '.(py|exe|php|PHP|Php|PHp|pHp|pHP|suspected)$'>\n"
                b"Order allow,deny\nDeny from all\n</FilesMatch>")
            (root / "functions.php").write_bytes(b"<?php\n/*WDG-CORE-START*/\n$k = 1;")
            (root / "license.php").write_bytes(b"<?php @eval($_SERVER['HTTP_X']);")
            (root / "xit-3x.gif").write_bytes(b"<?php echo 1;")
            (root / "53ad5d3163.php").write_bytes(
                b"<?php $c = $_COOKIE; $f = chr(98); $p = base64_decode($c['k']);")
            (root / "singIe.php").write_bytes(
                b"<!--Ab12Cd34-->\n<?php $k = $_POST['component'];")
            found = {(item["path"], item["rule"]) for item in scanner.scan_tree(root)["findings"]}
            self.assertTrue({
                ("wp-admin/css/colors/blue/blue/cache.php", "nested-dropper-dir"),
                ("wp-admin/css/colors/blue/blue/.htaccess", "php-lock-htaccess"),
                ("functions.php", "self-replicating-loader"),
                ("license.php", "tiny-eval-stub"),
                ("xit-3x.gif", "php-in-media-file"),
                ("singIe.php", "marker-post-decoder"),
                ("53ad5d3163.php", "small-cookie-loader"),
            } <= found, found)

    def test_legitimate_nested_packages_and_readme_samples_do_not_trigger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "vendor" / "phpseclib" / "phpseclib"
            package.mkdir(parents=True)
            (package / "bootstrap.php").write_bytes(b"<?php if (extension_loaded('mbstring')) {}")
            (root / "readme.txt").write_bytes(b"== Usage ==\n<?php the_widget(); ?>")
            (root / ".htaccess").write_bytes(
                b"<FilesMatch \"\\.(log|txt)$\">\nRequire all denied\n</FilesMatch>")
            self.assertEqual(scanner.scan_tree(root)["findings"], [])

    def test_antivirus_limits_are_incomplete_not_clean_or_malware(self):
        version = "ClamAV 1.5.5/28208/" + datetime.datetime.now(
            datetime.timezone.utc).strftime("%a %b %d %H:%M:%S %Y")
        outputs = [
            subprocess.CompletedProcess([], 0, stdout=version, stderr=""),
            subprocess.CompletedProcess([], 1, stdout=(
                "/volume/package.zip: Heuristics.Limits.Exceeded.MaxFiles FOUND\n"
                "Scanned files: 2\n"), stderr="")
        ]
        with patch.object(scanner.subprocess, "run", side_effect=outputs), \
                patch.object(scanner, "fleet_targets",
                             return_value=[("wordpress-site", "volume", Path("/volume"), None)]):
            report, code = scanner.antivirus_fleet()
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "INCOMPLETE")
        self.assertEqual(report["filesScanned"], 2)
        self.assertEqual(report["sites"][0]["findings"], [])

    def test_antivirus_rejects_stale_definitions_before_scanning(self):
        old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)
        version = "ClamAV 1.5.5/28208/" + old.strftime("%a %b %d %H:%M:%S %Y")
        with patch.object(scanner.subprocess, "run", return_value=
                          subprocess.CompletedProcess([], 0, stdout=version, stderr="")) as run:
            with self.assertRaisesRegex(ValueError, "stale"):
                scanner.antivirus_fleet()
            self.assertEqual(run.call_count, 1)

    def test_antivirus_timeout_preserves_engine_and_partial_detections(self):
        version = "ClamAV 1.5.5/28208/" + datetime.datetime.now(
            datetime.timezone.utc).strftime("%a %b %d %H:%M:%S %Y")
        with patch.object(scanner.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, stdout=version, stderr=""),
                subprocess.TimeoutExpired(["clamscan"], 1800,
                                          output=b"/volume/shell.php: PHP.Webshell FOUND\n")]), \
                patch.object(scanner, "fleet_targets",
                             return_value=[("wordpress-site", "volume", Path("/volume"), None)]):
            report, code = scanner.antivirus_fleet()
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "INCOMPLETE")
        self.assertEqual(report["engine"], version)
        self.assertIsNone(report["filesScanned"])
        self.assertEqual(report["sites"][0]["findings"],
                         [{"path": "shell.php", "signature": "PHP.Webshell"}])

    def test_antivirus_scans_each_site_and_orphan_volume_independently(self):
        version = "ClamAV 1.5.5/28208/" + datetime.datetime.now(
            datetime.timezone.utc).strftime("%a %b %d %H:%M:%S %Y")

        def run(command, **kwargs):
            if command[1] == "--version":
                return subprocess.CompletedProcess(command, 0, stdout=version, stderr="")
            if command[-1] == "/slow":
                raise subprocess.TimeoutExpired(command, kwargs["timeout"], output=b"")
            if command[-1] == "/orphan":
                return subprocess.CompletedProcess(command, 1, stderr="", stdout=(
                    "/orphan/wp-content/x.php: Php.Trojan FOUND\nScanned files: 7\n"))
            return subprocess.CompletedProcess(command, 0, stdout="Scanned files: 5\n", stderr="")

        targets = [("wordpress-a", "a_wordpress-files", Path("/clean"), None),
                   ("wordpress-b", "b_wordpress-files", Path("/slow"), None),
                   (None, "c_wordpress-files", Path("/orphan"), None)]
        with patch.object(scanner.subprocess, "run", side_effect=run), \
                patch.object(scanner, "fleet_targets", return_value=targets):
            report, code = scanner.antivirus_fleet(jobs=2, site_timeout=5)
        clean, slow, orphan = report["sites"]
        self.assertEqual((clean["filesScanned"], clean["errors"]), (5, []))
        self.assertIsNone(slow["filesScanned"])
        self.assertTrue(any("exceeded 5 seconds" in error for error in slow["errors"]))
        self.assertTrue(orphan["orphanVolume"])
        self.assertEqual(orphan["findings"],
                         [{"path": "wp-content/x.php", "signature": "Php.Trojan"}])
        self.assertIsNone(report["filesScanned"])
        self.assertEqual((code, report["status"]), (2, "INCOMPLETE"))


if __name__ == "__main__":
    unittest.main()
