"""Direct operator entry points for inspecting and exercising the allowlist."""
from contextlib import redirect_stdout
from dataclasses import asdict
import json
import sys

from mergemind.produck.client import Client
from mergemind.produck.policy import ALLOWLIST, ProduckError
from mergemind.produck.status import ProviderStatus
from mergemind.trace import Cancelled, Trace, epoch


def add_parser(sub) -> None:
    router = sub.add_parser("produck", help="inspect hosted providers and execute allowlisted reads")
    router.add_argument("--mode", choices=("live", "replay"), help="defaults to the current application backend mode")
    actions = router.add_subparsers(dest="produck_command", required=True)
    actions.add_parser("services", help="list indexed providers")
    actions.add_parser("status", help="check GitHub, Sentry and Vercel connection metadata")
    search = actions.add_parser("search", help="search a provider's indexed routes")
    search.add_argument("provider")
    search.add_argument("query")
    inspect = actions.add_parser("inspect", help="inspect the live schema of an allowlisted operation")
    inspect.add_argument("operation", choices=sorted(ALLOWLIST))
    call = actions.add_parser("call", help="execute an allowlisted upstream GET")
    call.add_argument("operation", choices=sorted(ALLOWLIST))
    call.add_argument("--path", default="{}", help="JSON object of path parameters")
    call.add_argument("--query", default="{}", help="JSON object of optional query parameters")


def run(args) -> int:
    client = Client.from_environment(mode=args.mode)
    try:
        if args.produck_command == "services":
            result = client.services()
        elif args.produck_command == "status":
            result = ProviderStatus(client).get()
        elif args.produck_command == "search":
            result = client.discover(args.provider, args.query)
        elif args.produck_command == "inspect":
            result = client.inspect(args.operation)
        else:
            try:
                path, query = json.loads(args.path), json.loads(args.query)
            except (ValueError, RecursionError):
                raise ProduckError("invalid_arguments") from None
            with redirect_stdout(sys.stderr):
                result = asdict(client.execute(args.operation, path, query=query, trace=Trace("_produck"), run_epoch=epoch()))
        print(json.dumps(result, ensure_ascii=True))
        if args.produck_command == "status" and result["router"] not in {"ok", "replay"}:
            return 1
        return 0
    except ProduckError as exc:
        print(json.dumps({"error": exc.as_dict()}), file=sys.stderr)
    except Cancelled as exc:
        print(json.dumps({"error": {"code": exc.code}}), file=sys.stderr)
    return 1
