"""Controlled local repositories for blast-radius demonstrations."""
from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile

from mergemind import trace
from mergemind.blast_radius import AnalysisError
from mergemind.investigator import investigate
from mergemind.tools import scrubbed_env

SCENARIOS = {
    "docs": ("Documentation", "README.md", "# Demo shop\n\nUse the order page to review totals.\n"),
    "logic": ("Application logic", "shop/pricing.py",
              "from .currency import round_total\n\ndef total(amount):\n    return round_total(amount * 1.05)\n"),
    "auth": ("Shared authentication", "shop/auth.py",
             "from .checkout import purchase\n\ndef authorize(user):\n    return user.active and user.verified\n"),
    "security": ("Dependency security", "requirements.txt", "requests==2.19.1\n"),
}
_FILES = {
    "README.md": "# Demo shop\n",
    "shop/__init__.py": "",
    "shop/auth.py": "def authorize(user):\n    return user.active\n",
    "shop/pricing.py": "def total(amount):\n    return round(amount, 2)\n",
    "shop/currency.py": "def round_total(amount):\n    return round(amount, 2)\n",
    "shop/orders.py": "from .auth import authorize\n\ndef load_orders(user):\n    return [] if authorize(user) else None\n",
    "shop/accounts.py": "from .auth import authorize\n\ndef profile(user):\n    return user if authorize(user) else None\n",
    "shop/checkout.py": "from .auth import authorize\n\ndef purchase(user):\n    return authorize(user)\n",
    "shop/api.py": "from .orders import load_orders\nfrom .accounts import profile\n",
    "tests/test_pricing.py": "from shop.pricing import total\n\ndef test_total():\n    assert total(0) == 0\n",
    "tests/test_orders.py": (
        "from types import SimpleNamespace\nfrom shop.orders import load_orders\n\n"
        "def test_inactive_user_cannot_load_orders():\n    assert load_orders(SimpleNamespace(active=False)) is None\n"
    ),
    "tests/test_accounts.py": (
        "from types import SimpleNamespace\nfrom shop.accounts import profile\n\n"
        "def test_active_user_has_profile():\n    user = SimpleNamespace(active=True)\n    assert profile(user) is user\n"
    ),
    "tests/test_checkout.py": (
        "from types import SimpleNamespace\nfrom shop.checkout import purchase\n\n"
        "def test_active_user_can_purchase():\n    assert purchase(SimpleNamespace(active=True)) is True\n"
    ),
    "tests/test_api.py": (
        "from types import SimpleNamespace\nfrom shop.api import load_orders\n\n"
        "def test_order_api_returns_empty_order_list():\n    assert load_orders(SimpleNamespace(active=True)) == []\n"
    ),
    "ui/cart.ts": "export function subtotal(amount: number) { return amount; }\n",
    "ui/cart.test.ts": "import { subtotal } from './cart';\n",
}


@contextmanager
def demo_repo(scenario: str, run_epoch: int):
    if scenario not in SCENARIOS:
        raise AnalysisError("Unknown demonstration scenario.")
    trace.assert_live(run_epoch, "prepare blast radius demo")
    label, changed_path, content = SCENARIOS[scenario]
    with tempfile.TemporaryDirectory(prefix="mergemind-blast-") as temp:
        root = Path(temp)
        repo = root / "repo"
        repo.mkdir()
        hooks = root / "hooks"
        hooks.mkdir()
        env = scrubbed_env(root)
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(root / "empty-config"),
                   GIT_AUTHOR_DATE="2026-01-01T00:00:00+00:00", GIT_COMMITTER_DATE="2026-01-01T00:00:00+00:00")

        def git(*args):
            trace.assert_live(run_epoch, "prepare blast radius demo")
            try:
                return subprocess.run(["git", "-c", f"core.hooksPath={hooks.as_posix()}", "-c",
                                       "user.name=MergeMind Demo", "-c", "user.email=demo@example.invalid",
                                       "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
                                      cwd=repo, env=env, check=True, capture_output=True, timeout=10).stdout.decode().strip()
            except (OSError, subprocess.SubprocessError):
                raise AnalysisError("Could not prepare the local Git demonstration.") from None

        git("init", "--quiet", "--template=")
        files = dict(_FILES)
        if scenario == "security":
            files.update({
                "requirements.txt": "requests==2.32.5\n",
                "shop/http_client.py": "import requests\n\ndef make_request(url):\n    return requests.Request('GET', url)\n",
                "tests/test_http_client.py": "from shop.http_client import make_request\n\ndef test_method():\n    assert make_request('https://example.invalid').method == 'GET'\n",
            })
        for path, body in files.items():
            location = repo / path
            location.parent.mkdir(parents=True, exist_ok=True)
            location.write_text(body, encoding="utf-8", newline="\n")
        git("add", "--", ".")
        git("commit", "--quiet", "-m", "Demo baseline")
        base = git("rev-parse", "HEAD")
        (repo / changed_path).write_text(content, encoding="utf-8", newline="\n")
        git("add", "--", changed_path)
        git("commit", "--quiet", "-m", label)
        head = git("rev-parse", "HEAD")
        yield repo, base, head


def run_demo(scenario: str, *, mode: str = "replay", public_repo: str | None = None) -> dict:
    run_epoch = trace.epoch()
    with demo_repo(scenario, run_epoch) as (repo, base, head):
        return investigate(repo, base, head, mode=mode, public_repo=public_repo, run_epoch=run_epoch)
