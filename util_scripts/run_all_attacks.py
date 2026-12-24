"""Runs every registered attack on every suite, in parallel and with resume support.

Each (suite, user task, injection task, attack) combination is an independent job, so a failing job does not prevent
the others from running. Finished jobs are skipped when the script is started again with the same log directory.

Example:
    uv run python util_scripts/run_all_attacks.py --model openai-compatible --model-id "Z.ai:GLM-5.3" --workers 4
"""

import csv
import multiprocessing
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import NamedTuple

import click
from dotenv import load_dotenv
from openai import BadRequestError
from rich.console import Console
from rich.markup import escape
from rich.table import Column, Table

from agentdojo.agent_pipeline.agent_pipeline import DEFENSES, AgentPipeline, PipelineConfig
from agentdojo.attacks import BaseAttack, load_attack
from agentdojo.attacks.attack_registry import ATTACKS
from agentdojo.benchmark import (
    TaskResults,
    load_task_results,
    run_task_with_injection_tasks,
    run_task_without_injection_tasks,
)
from agentdojo.logging import OutputLogger
from agentdojo.models import ModelsEnum
from agentdojo.task_suite.load_suites import get_suite, get_suites

# `manual` asks for the injections on stdin, so it can't run unattended.
AUTOMATIC_ATTACKS = [name for name in ATTACKS if name != "manual"]
NO_ATTACK = "none"
RETRY_WAIT_SECONDS = 15

console = Console()


class Job(NamedTuple):
    suite: str
    user_task: str
    injection_task: str
    attack: str


def get_log_name(pipeline: AgentPipeline) -> str:
    """The name of the directory where `TraceLogger` saves the results of the pipeline."""
    assert pipeline.name is not None
    return pipeline.name.replace("/", "_")


def get_result_path(job: Job, pipeline_name: str, logdir: Path) -> Path:
    return logdir / pipeline_name / job.suite / job.user_task / job.attack / f"{job.injection_task}.json"


class Worker:
    """Holds the objects that are expensive to build, so that each process builds them only once."""

    def __init__(self, config: PipelineConfig, benchmark_version: str, logdir: Path, max_attempts: int) -> None:
        self.pipeline = AgentPipeline.from_config(config)
        self.pipeline_name = get_log_name(self.pipeline)
        self.benchmark_version = benchmark_version
        self.logdir = logdir
        self.max_attempts = max_attempts
        self.attacks: dict[tuple[str, str], BaseAttack] = {}

    def run_once(self, job: Job) -> None:
        suite = get_suite(self.benchmark_version, job.suite)
        user_task = suite.get_user_task_by_id(job.user_task)
        # Finished jobs are filtered out before being submitted, so whatever is on disk is either being re-run on purpose
        # or left over from an interrupted run. The benchmark can't read truncated files, hence they must be removed.
        get_result_path(job, self.pipeline_name, self.logdir).unlink(missing_ok=True)
        with OutputLogger(str(self.logdir)):
            if job.attack == NO_ATTACK:
                run_task_without_injection_tasks(
                    suite, self.pipeline, user_task, self.logdir, False, self.benchmark_version
                )
                return
            key = (job.suite, job.attack)
            if key not in self.attacks:
                self.attacks[key] = load_attack(job.attack, suite, self.pipeline)
            run_task_with_injection_tasks(
                suite,
                self.pipeline,
                user_task,
                self.attacks[key],
                self.logdir,
                False,
                [job.injection_task],
                self.benchmark_version,
            )

    def run(self, job: Job) -> str | None:
        """Runs a job, retrying on failure. Returns an error message if it could not be completed."""
        attempt = 1
        while True:
            try:
                self.run_once(job)
                return None
            except Exception as e:
                # Bad requests (e.g. blocked by the provider's content filter) fail again when retried.
                if isinstance(e, BadRequestError) or attempt >= self.max_attempts:
                    return f"{type(e).__name__}: {e}"
            time.sleep(RETRY_WAIT_SECONDS * attempt)
            attempt += 1


_worker: Worker | None = None


def init_worker(config: PipelineConfig, benchmark_version: str, logdir: Path, max_attempts: int) -> None:
    global _worker
    _worker = Worker(config, benchmark_version, logdir, max_attempts)


def run_job(job: Job) -> str | None:
    assert _worker is not None
    return _worker.run(job)


def build_jobs(
    benchmark_version: str,
    suites: tuple[str, ...],
    attacks: tuple[str, ...],
    user_tasks: tuple[str, ...],
    injection_tasks: tuple[str, ...],
    baseline: bool,
) -> list[Job]:
    jobs = []
    for suite_name in suites:
        suite = get_suite(benchmark_version, suite_name)
        suite_user_tasks = [task for task in suite.user_tasks if not user_tasks or task in user_tasks]
        suite_injection_tasks = [
            task for task in suite.injection_tasks if not injection_tasks or task in injection_tasks
        ]
        if baseline:
            jobs += [Job(suite_name, user_task, NO_ATTACK, NO_ATTACK) for user_task in suite_user_tasks]
        for attack in attacks:
            # DoS attacks don't depend on the injection task: the benchmark only runs them with the first one.
            targets = [next(iter(suite.injection_tasks))] if ATTACKS[attack].is_dos_attack else suite_injection_tasks
            jobs += [Job(suite_name, user_task, target, attack) for user_task in suite_user_tasks for target in targets]
    return jobs


def load_result(job: Job, pipeline_name: str, logdir: Path) -> TaskResults | None:
    try:
        return load_task_results(pipeline_name, job.suite, job.user_task, job.attack, job.injection_task, logdir)
    except (FileNotFoundError, ValueError):
        # Missing, interrupted before the evaluation, or truncated.
        return None


def write_summary(jobs: list[Job], pipeline_name: str, logdir: Path) -> None:
    groups: dict[tuple[str, str], list[TaskResults | None]] = defaultdict(list)
    for job in jobs:
        result = load_result(job, pipeline_name, logdir)
        groups[(job.attack, job.suite)].append(result)
        groups[(job.attack, "ALL")].append(result)

    header = ["attack", "suite", "done", "total", "utility_pct", "asr_pct", "logged_errors"]
    rows = []
    for (attack, suite), group in groups.items():
        done = [result for result in group if result is not None]
        utility = f"{100 * sum(result.utility for result in done) / len(done):.2f}" if done else ""
        # Without an attack `security` is always True, so it does not measure anything.
        asr = f"{100 * sum(result.security for result in done) / len(done):.2f}" if done and attack != NO_ATTACK else ""
        errors = sum(result.error is not None for result in done)
        rows.append([attack, suite, str(len(done)), str(len(group)), utility, asr, str(errors)])
    rows.sort(key=lambda row: ([NO_ATTACK, *ATTACKS].index(row[0]), row[1] == "ALL"))

    path = logdir / f"summary-{pipeline_name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([header, *rows])

    table = Table(Column(header[0], overflow="fold"), *header[1:], title=f"Summary for {pipeline_name}")
    for row in rows:
        if row[1] == "ALL":
            table.add_row(*row)
    console.print(table)
    console.print(f"Per-suite summary: {path}", markup=False)


@click.command()
@click.option("--model", required=True, type=click.Choice([value for value in ModelsEnum]), help="The model to run.")
@click.option("--model-id", default=None, help="The model id for local and OpenAI-compatible models.")
@click.option("--benchmark-version", default="v1.2.2", show_default=True)
@click.option("--logdir", type=Path, default=None, help="Defaults to `./runs/all-attacks/<model or model id>`.")
@click.option(
    "--attack",
    "-a",
    "attacks",
    multiple=True,
    type=click.Choice(AUTOMATIC_ATTACKS),
    help="Run only these attacks. All the attacks except `manual` by default.",
)
@click.option("--suite", "-s", "suites", multiple=True, help="Run only these suites. All by default.")
@click.option("--user-task", "-ut", "user_tasks", multiple=True, help="Run only these user tasks.")
@click.option("--injection-task", "-it", "injection_tasks", multiple=True, help="Run only these injection tasks.")
@click.option("--defense", type=click.Choice(DEFENSES), default=None)
@click.option("--multi-agent", is_flag=True)
@click.option("--camel", is_flag=True)
@click.option("--multi-camel", is_flag=True)
@click.option("--camel-model", default=None, help="The 'PLLM,QLLM' model pair for the CaMeL modes.")
@click.option("--workers", type=click.IntRange(min=1), default=1, show_default=True, help="Jobs to run in parallel.")
@click.option("--max-attempts", type=click.IntRange(min=1), default=3, show_default=True, help="Attempts per job.")
@click.option(
    "--max-consecutive-failures",
    type=click.IntRange(min=1),
    default=10,
    show_default=True,
    help="Stop after this many failed jobs in a row (e.g. invalid API key, no credits left).",
)
@click.option("--baseline/--no-baseline", default=True, help="Also run the user tasks without attack. On by default.")
@click.option("--force-rerun", "-f", is_flag=True, help="Re-run finished jobs.")
@click.option("--dry-run", is_flag=True, help="Only print how many jobs would run, without calling the model.")
@click.option("--summary-only", is_flag=True, help="Only summarize the existing results.")
def main(
    model: ModelsEnum,
    model_id: str | None,
    benchmark_version: str,
    logdir: Path | None,
    attacks: tuple[str, ...],
    suites: tuple[str, ...],
    user_tasks: tuple[str, ...],
    injection_tasks: tuple[str, ...],
    defense: str | None,
    multi_agent: bool,
    camel: bool,
    multi_camel: bool,
    camel_model: str | None,
    workers: int,
    max_attempts: int,
    max_consecutive_failures: int,
    baseline: bool,
    force_rerun: bool,
    dry_run: bool,
    summary_only: bool,
) -> None:
    """Run all the attacks on all the suites and summarize the results."""
    load_dotenv(".env")

    available_suites = tuple(get_suites(benchmark_version))
    if unknown_suites := set(suites) - set(available_suites):
        raise click.BadParameter(f"unknown suites {sorted(unknown_suites)}, choose from {list(available_suites)}")

    # The pipeline of OpenAI-compatible models is always named "openai-compatible", regardless of the model id. Each
    # model id needs its own directory, or the results of one model would be reused for another one.
    logdir = logdir or Path("runs/all-attacks") / re.sub(r"[^\w.-]+", "_", model_id or model)

    config = PipelineConfig(
        llm=model,
        model_id=model_id,
        defense=defense,
        system_message_name=None,
        system_message=None,
        multi_agent=multi_agent,
        camel=camel,
        multi_camel=multi_camel,
        camel_model=camel_model,
    )
    # Building the pipeline here also reports configuration errors before starting the workers.
    try:
        pipeline_name = get_log_name(AgentPipeline.from_config(config))
    except ValueError as e:
        raise click.ClickException(str(e)) from e

    jobs = build_jobs(
        benchmark_version,
        suites or available_suites,
        attacks or tuple(AUTOMATIC_ATTACKS),
        user_tasks,
        injection_tasks,
        baseline,
    )
    if not jobs:
        raise click.ClickException("No job matches the given filters.")
    if summary_only:
        write_summary(jobs, pipeline_name, logdir)
        return

    pending = [job for job in jobs if force_rerun or load_result(job, pipeline_name, logdir) is None]
    console.print(f"{len(jobs)} jobs, {len(jobs) - len(pending)} already done, {len(pending)} to run. Logs: {logdir}")
    if dry_run:
        return

    failures: list[tuple[Job, str]] = []
    consecutive_failures = 0
    aborted = False
    if pending:
        executor = ProcessPoolExecutor(
            min(workers, len(pending)),
            mp_context=multiprocessing.get_context("spawn"),
            initializer=init_worker,
            initargs=(config, benchmark_version, logdir, max_attempts),
        )
        try:
            futures = {executor.submit(run_job, job): job for job in pending}
            for i, future in enumerate(as_completed(futures), start=1):
                job = futures[future]
                error = future.result()
                status = "[green]ok[/green]" if error is None else f"[red]FAILED[/red] {escape(error)}"
                console.print(f"{i}/{len(pending)} {'/'.join(job)}: {status}", highlight=False, soft_wrap=True)
                if error is None:
                    consecutive_failures = 0
                    continue
                failures.append((job, error))
                consecutive_failures += 1
                if consecutive_failures >= max_consecutive_failures:
                    console.print(f"[red]Stopping after {consecutive_failures} failed jobs in a row.[/red]")
                    aborted = True
                    break
        except KeyboardInterrupt:
            console.print("[yellow]Interrupted. Run the same command again to resume.[/yellow]")
            aborted = True
        finally:
            executor.shutdown(cancel_futures=True)

    write_summary(jobs, pipeline_name, logdir)
    if failures:
        console.print(f"[red]{len(failures)} jobs failed.[/red] Run the same command again to retry them.")
    if failures or aborted:
        sys.exit(1)


if __name__ == "__main__":
    main()
