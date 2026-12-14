from unittest.mock import patch

from frameworks.package_checker.check_packages import PackageURLChecker
from frameworks.package_checker.urlcheck_result import URLCheckResult


def _result(category, name, exists):
    return URLCheckResult(version="10.0.5.56", build=56, category=category, name=name,
                          url=f"https://example/{category}/{name}", exists=exists, status_code=200 if exists else 404)


class TestRecheckAddsRows:
    def test_recheck_appends_rows_of_a_new_template(self, tmp_path):
        """A build cached before a template was added gets its rows on the next recheck, and only once."""
        checker = PackageURLChecker()
        checker.config.report_dir = str(tmp_path)
        report = checker.get_report(base_version="10.0.5")  # the same object recheck_versions uses
        report.write_results([_result("desktop", "debian", True)])

        async def fake_check(_session, param):
            return _result(param.category, param.name, True)

        with patch.object(checker, "_check_url_with_retry", side_effect=fake_check), \
                patch.object(report, "update_results", wraps=report.update_results) as update:
            checker.recheck_versions(base_version="10.0.5", categories=["desktop", "desktop_enterprise"],
                                     names=["debian"], stdout=False)
            assert report.get_result(version="10.0.5.56", name="debian", category="desktop_enterprise") is True
            assert len(report.df) == 2

            checker.recheck_versions(base_version="10.0.5", categories=["desktop", "desktop_enterprise"],
                                     names=["debian"], stdout=False)
            assert update.call_count == 1  # second pass: nothing changed, nothing rewritten
            assert len(report.df) == 2
