"""CLI for donna-train: start / pause / resume / status / queue / window / …"""
from __future__ import annotations

import argparse
import json
import sys

from donna_train import jobs
from donna_train.adapter_check import run_adapter_check


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="donna-train")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start", help="Start a train or generate job")
    p_start.add_argument("job", choices=["train", "generate"])
    p_start.add_argument(
        "--dry-run",
        action="store_true",
        help="Update state without spawning processes",
    )

    sub.add_parser("pause", help="Pause the running job (SIGTERM)")
    sub.add_parser("resume", help="Resume the paused job")
    sub.add_parser("status", help="Show runner status")

    p_queue = sub.add_parser("queue", help="List or add queued jobs")
    qsub = p_queue.add_subparsers(dest="queue_cmd")
    qsub.add_parser("list", help="List queue")
    p_add = qsub.add_parser("add", help="Add a job to the queue")
    p_add.add_argument("job", choices=["train", "generate"])

    p_window = sub.add_parser(
        "window", help="Override night window open|close for launchd"
    )
    p_window.add_argument("mode", choices=["open", "close"])

    p_launchd = sub.add_parser(
        "launchd", help="Install launchd plist templates (does not load)"
    )
    p_launchd.add_argument(
        "launchd_cmd", choices=["install"], help="install: copy plists only"
    )

    sub.add_parser(
        "adapter-check",
        help="Tiny MLX LoRA → GGUF → llama-server --lora smoke test",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.cmd == "start":
            st = jobs.start_job(
                args.job, dry_run=args.dry_run, spawn=not args.dry_run
            )
            print(json.dumps(st.to_dict(), indent=2))
            return 0

        if args.cmd == "pause":
            st = jobs.pause_job()
            print(json.dumps(st.to_dict(), indent=2))
            return 0

        if args.cmd == "resume":
            st = jobs.resume_job()
            print(json.dumps(st.to_dict(), indent=2))
            return 0

        if args.cmd == "status":
            print(json.dumps(jobs.status_dict(), indent=2))
            return 0

        if args.cmd == "queue":
            if args.queue_cmd in (None, "list"):
                items = jobs.queue_list()
                print(
                    json.dumps(
                        [
                            {
                                "id": j.id,
                                "type": j.type,
                                "status": j.status,
                            }
                            for j in items
                        ],
                        indent=2,
                    )
                )
                return 0
            if args.queue_cmd == "add":
                job = jobs.queue_add(args.job)
                print(json.dumps({"id": job.id, "type": job.type}, indent=2))
                return 0
            parser.error("queue requires list|add")

        if args.cmd == "window":
            st = jobs.set_window(args.mode)
            print(json.dumps(st.to_dict(), indent=2))
            return 0

        if args.cmd == "launchd":
            print(jobs.launchd_install())
            return 0

        if args.cmd == "adapter-check":
            report = run_adapter_check()
            print(json.dumps(report, indent=2))
            return 0 if report.get("pass") else 1

    except jobs.JobError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    parser.error(f"unknown command {args.cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
