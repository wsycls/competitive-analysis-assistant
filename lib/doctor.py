"""
环境检查工具 — Doctor。

用法：
    python lib/doctor.py          # 独立运行
    python cli.py --doctor        # CLI 模式
    python cli.py doctor          # 子命令模式

检查项目：
    1. Python 版本 >= 3.12
    2. 当前工作目录是否为项目根目录（存在 pyproject.toml）
    3. 核心依赖是否可用
    4. 项目模块是否可导入
    5. 测试能否运行（至少 import 检查）
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class DoctorReport:
    """环境检查报告。"""

    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    checks: list[tuple[str, bool, str]] = field(default_factory=list)
    # (check_name, passed, detail)

    def add(self, name: str, passed: bool, detail: str = "") -> None:
        self.checks.append((name, passed, detail))

    @property
    def all_passed(self) -> bool:
        return all(p for _, p, _ in self.checks)

    @property
    def passed_count(self) -> int:
        return sum(1 for _, p, _ in self.checks if p)

    @property
    def failed_count(self) -> int:
        return sum(1 for _, p, _ in self.checks if not p)

    def render(self) -> str:
        lines = []
        lines.append("=" * 60)
        lines.append("  环境检查报告 (Doctor Report)")
        lines.append(f"  时间: {self.timestamp}")
        lines.append("=" * 60)
        lines.append("")

        for name, passed, detail in self.checks:
            icon = "[OK]" if passed else "[FAIL]"
            lines.append(f"  {icon}  {name}")
            if detail:
                lines.append(f"       {detail}")
            if not passed:
                lines.append("")

        lines.append("")
        lines.append("-" * 60)
        lines.append(f"  结果: {self.passed_count} 通过, {self.failed_count} 失败, "
                      f"{len(self.checks)} 总计")
        lines.append("-" * 60)

        if not self.all_passed:
            lines.append("")
            lines.append("  请修复以上 [FAIL] 项后重试。")
            lines.append("  详见 README.md 中的安装步骤。")

        return "\n".join(lines)


def run_doctor(project_root: str | None = None) -> DoctorReport:
    """
    执行完整的环境检查。

    Args:
        project_root: 项目根目录路径。默认为当前目录。

    Returns:
        DoctorReport。
    """
    if project_root is None:
        project_root = os.getcwd()

    report = DoctorReport()

    # ── 检查1: Python 版本 ──
    vi = sys.version_info
    py_ok = vi >= (3, 12)
    report.add(
        "Python 版本 >= 3.12",
        py_ok,
        f"当前: Python {vi.major}.{vi.minor}.{vi.micro} — "
        + ("满足要求" if py_ok else f"需要 >= 3.12，请使用 py -3.12"),
    )

    # ── 检查2: 项目根目录 ──
    root_path = Path(project_root)
    toml_path = root_path / "pyproject.toml"
    toml_ok = toml_path.exists()
    report.add(
        "当前目录包含 pyproject.toml",
        toml_ok,
        f"当前目录: {root_path.absolute()}\n"
        + ("       找到 pyproject.toml" if toml_ok
           else f"       未找到 pyproject.toml，请 cd 到项目根目录"),
    )

    if not toml_ok:
        # 尝试在父目录查找
        for parent in root_path.parents:
            if (parent / "pyproject.toml").exists():
                report.add(
                    "提示: 找到项目根目录",
                    True,
                    f"项目根目录位于: {parent.absolute()}\n"
                    f"       请运行: cd {parent.absolute()}",
                )
                break

    # ── 检查3: 核心模块导入 ──
    modules_to_check = [
        ("models", "数据模型包"),
        ("models.brief", "ProductBrief + JSON Schema"),
        ("models.competitor", "竞品模型"),
        ("stages", "流水线编排"),
        ("stages.stage1_concept", "阶段1 - 概念解析"),
        ("lib", "工具库"),
        ("lib.json_validator", "JSON Schema 校验器"),
        ("lib.session", "会话持久化"),
        ("adapters", "API 适配器"),
        ("adapters.app_store", "App Store 适配器"),
    ]

    for module_name, description in modules_to_check:
        try:
            __import__(module_name)
            report.add(f"导入 {module_name}", True, description)
        except Exception as exc:
            report.add(f"导入 {module_name}", False, f"{description} — {exc}")

    # ── 检查4: 可选依赖 ──
    optional_deps = [
        ("jinja2", "Jinja2 模板引擎 (报告渲染)"),
        ("httpx", "httpx HTTP 客户端"),
        ("dotenv", "python-dotenv 环境文件加载"),
        ("google_play_scraper", "Google Play 搜索 (可选)"),
        ("openpyxl", "Excel 导出 (阶段4/5)"),
        ("docx", "Word 导出 (阶段10)"),
        ("pytest", "pytest 测试框架"),
    ]

    for dep_name, description in optional_deps:
        try:
            __import__(dep_name)
            report.add(f"依赖 {dep_name}", True, description)
        except ImportError:
            # 区分"必需"和"可选"
            if dep_name in ("jinja2", "httpx"):
                report.add(
                    f"依赖 {dep_name} [必需]",
                    False,
                    f"{description} — 未安装。运行: pip install {dep_name}",
                )
            else:
                report.add(
                    f"依赖 {dep_name} [可选]",
                    True,
                    f"{description} — 未安装（功能暂不可用）",
                )

    # ── 检查5: 测试可运行性 ──
    required_test_files = [
        "tests/test_models/test_base.py",
        "tests/test_models/test_brief.py",
        "tests/test_models/test_competitor.py",
        "tests/test_lib/test_json_validator.py",
        "tests/test_lib/test_confidence.py",
        "tests/test_lib/test_session.py",
        "tests/test_stages/test_stage1_bridge.py",
        "tests/run_all_tests.py",
    ]
    missing_tests = []
    for tf in required_test_files:
        if not (root_path / tf).exists():
            missing_tests.append(tf)

    if missing_tests:
        report.add(
            "测试文件完整",
            False,
            f"缺少: {', '.join(missing_tests)}",
        )
    else:
        # 尝试运行一个简单导入
        try:
            sys.path.insert(0, str(root_path))
            __import__("tests.run_all_tests")
            discovered_tests = list((root_path / "tests").rglob("test_*.py"))
            report.add(
                "测试可运行",
                True,
                f"发现 {len(discovered_tests)} 个 pytest 测试文件\n"
                "       核心离线测试: python -m pytest "
                "tests/test_models tests/test_lib tests/test_contracts -q\n"
                "       完整回归: python -m pytest",
            )
        except Exception as exc:
            report.add(
                "测试可运行",
                False,
                f"测试导入失败: {exc}",
            )

    # ── 检查6: LLM 配置 ──
    llm_provider = os.environ.get("LLM_PROVIDER", "none")
    llm_enabled = os.environ.get("LLM_ENABLED", "false").lower() == "true"
    llm_key = os.environ.get("LLM_API_KEY", "")
    llm_model = os.environ.get("LLM_MODEL", "none")

    report.add("LLM Enabled", True, f"LLM_ENABLED={llm_enabled}")
    report.add("LLM Provider", True, f"Provider: {llm_provider}")
    report.add("LLM API Key", True, f"Key present: {bool(llm_key)} (value hidden)")
    report.add("LLM Model", True, f"Model: {llm_model or 'none'}")

    if llm_enabled and llm_provider == "claude_cli":
        import subprocess
        try:
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            r = subprocess.run(
                ["claude", "--version"],
                capture_output=True, timeout=10,
                env=env, shell=False,
            )
            if r.returncode == 0:
                version = r.stdout.decode("utf-8-sig", errors="replace").strip()[:80]
                report.add("Claude CLI", True, f"Available: {version}")
            else:
                stderr = r.stderr.decode("utf-8", errors="replace")[:100]
                report.add("Claude CLI", False, f"Exit code {r.returncode}: {stderr}")
        except FileNotFoundError:
            report.add("Claude CLI", False, "claude command not found in PATH")
        except Exception as e:
            report.add("Claude CLI", False, str(e)[:80])
    elif llm_enabled and llm_provider in ("anthropic", "openai_compatible"):
        report.add("API Key check", bool(llm_key), "Key present" if llm_key else "Key missing")
        base = os.environ.get("LLM_API_BASE", "")
        report.add("API Base", bool(base), base[:60] if base else "Not configured")
    else:
        report.add("Semantic Mode", True, "semantic_mode=manual")

    # ── 检查7: 网络 ──
    try:
        import urllib.request
        urllib.request.urlopen("https://itunes.apple.com", timeout=5)
        report.add("Network (App Store)", True, "itunes.apple.com reachable")
    except Exception:
        report.add("Network (App Store)", True, "itunes.apple.com NOT reachable (discover will fail)")

    # ── 检查8: Excel 依赖 ──
    try:
        __import__("openpyxl")
        report.add("openpyxl (Excel)", True, "Review Excel generation available")
    except ImportError:
        report.add("openpyxl (Excel)", False, "Not installed. Run: pip install openpyxl")

    # ── 检查9: runs/ 目录 ──
    runs_dir = root_path / "runs"
    runs_ok = runs_dir.exists()
    report.add(
        "runs/ 目录存在",
        runs_ok,
        "会话持久化目录已创建" if runs_ok else "将在首次运行时自动创建",
    )

    return report


# ================================================================
# CLI 入口
# ================================================================

def main():
    """独立运行 doctor。"""
    report = run_doctor()
    print(report.render())
    return 0 if report.all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
