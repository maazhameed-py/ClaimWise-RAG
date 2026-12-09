"""Summarise the Locust matrix into a table and graphs.

Run: python loadtest/plot.py --mode mock
Reads loadtest/results/<mode>; writes summary.csv, summary.md and PNG graphs next to it.
"""

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).parent
RUN = re.compile(r"(?P<mode>\w+)_r(?P<r>\d+)_u(?P<u>\d+)_stats\.csv")
MIB = {"B": 1 / 1048576, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}


def read_run(path: Path) -> dict[str, float]:
    with path.open() as f:
        row = next(r for r in csv.DictReader(f) if r["Name"] == "Aggregated")
    total, failed = int(row["Request Count"]), int(row["Failure Count"])
    return {
        "requests": total,
        "rps": float(row["Requests/s"]),
        "avg_ms": float(row["Average Response Time"]),
        "p95_ms": float(row["95%"]),
        "error_pct": 100 * failed / total if total else 0.0,
    }


def read_resources(path: Path) -> dict[str, float]:
    """Peak total CPU % and memory (MiB) over the app containers, summed per sample."""
    if not path.exists():
        return {"cpu_pct": 0.0, "mem_mib": 0.0}
    samples: dict[int, list[tuple[float, float]]] = defaultdict(list)
    index, last = 0, None
    for line in path.read_text().splitlines():
        name, cpu, mem = line.split(",", 2)
        if last is not None and name <= last:
            index += 1
        last = name
        used = mem.split("/")[0].strip()
        match = re.fullmatch(r"([\d.]+)(\w+)", used)
        if not match:
            continue
        samples[index].append((float(cpu.rstrip("%")), float(match[1]) * MIB.get(match[2], 0)))
    if not samples:
        return {"cpu_pct": 0.0, "mem_mib": 0.0}
    return {
        "cpu_pct": max(sum(c for c, _ in v) for v in samples.values()),
        "mem_mib": max(sum(m for _, m in v) for v in samples.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="mock")
    args = parser.parse_args()
    folder = HERE / "results" / args.mode

    rows = []
    for path in sorted(folder.glob("*_stats.csv")):
        match = RUN.fullmatch(path.name)
        if not match:
            continue
        tag = path.name.removesuffix("_stats.csv")
        rows.append(
            {
                "replicas": int(match["r"]),
                "users": int(match["u"]),
                **read_run(path),
                **read_resources(folder / f"{tag}.stats.csv"),
            }
        )
    rows.sort(key=lambda r: (r["replicas"], r["users"]))
    fields = [
        "replicas",
        "users",
        "requests",
        "rps",
        "avg_ms",
        "p95_ms",
        "error_pct",
        "cpu_pct",
        "mem_mib",
    ]
    with (folder / "summary.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: round(r[k], 2) for k in fields} for r in rows)
    lines = [
        "| Replicas | Users | Req/s | Avg ms | P95 ms | Errors % | Peak CPU % | Peak mem MiB |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['replicas']} | {r['users']} | {r['rps']:.1f} | {r['avg_ms']:.0f} | "
        f"{r['p95_ms']:.0f} | "
        f"{r['error_pct']:.1f} | {r['cpu_pct']:.0f} | {r['mem_mib']:.0f} |"
        for r in rows
    ]
    (folder / "summary.md").write_text("\n".join(lines) + "\n")

    charts = [
        ("rps", "Throughput (requests/s)", "throughput.png"),
        ("p95_ms", "P95 latency (ms)", "p95_latency.png"),
        ("error_pct", "Error rate (%)", "errors.png"),
        ("cpu_pct", "Peak CPU (% of one core, all containers)", "cpu.png"),
        ("mem_mib", "Peak memory (MiB, all containers)", "memory.png"),
    ]
    for key, label, filename in charts:
        fig, ax = plt.subplots(figsize=(6, 4))
        for replicas in sorted({r["replicas"] for r in rows}):
            points = [(r["users"], r[key]) for r in rows if r["replicas"] == replicas]
            ax.plot(*zip(*points, strict=True), marker="o", label=f"{replicas} replica(s)")
        ax.set_xlabel("Concurrent users")
        ax.set_ylabel(label)
        ax.set_title(f"{label} ({args.mode} LLM)")
        ax.grid(alpha=0.3)
        ax.legend()
        fig.tight_layout()
        fig.savefig(folder / filename, dpi=130)
        plt.close(fig)
    print(f"{len(rows)} runs summarised in {folder}")


if __name__ == "__main__":
    main()
