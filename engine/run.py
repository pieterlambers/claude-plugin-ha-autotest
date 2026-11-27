#!/usr/bin/env python3
"""Runs a test project in a container without network. Runs on the computer, standard library only.

    run.py test PROJECT [--compare-jumps | --against CONFIG_DIR | --no-jumps] [-- pytest arguments]
    run.py setup [PROJECT] [--yes]     check the needed tools; with --yes install what is missing
    run.py resolve HA_VERSION          look up the matching test package (asks pypi.org)
    run.py build PROJECT --yes         build the test image (downloads from Docker Hub and PyPI)
    run.py drift PROJECT --live DIR    compare the config under test with a copy of the live files
"""
import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
from report import compare, risk_assessment  # noqa: E402

MARKER = "@@HA_AUTOTEST@@"
RESULTS = "ha-autotest-results"
PACKAGE = "pytest-homeassistant-custom-component"
CONFIG_SUFFIXES = (".yaml", ".yml", ".jinja", ".jinja2")
PYTEST_INI = """[pytest]
asyncio_mode = auto
testpaths = tests
addopts = -p no:cacheprovider --tb=short --show-capture=no
log_level = WARNING
timeout = 300
"""


def stop(message):
    sys.exit(f"ha-autotest: {message}")


def load_project(folder):
    folder = Path(folder).resolve()
    file = folder / "ha-autotest.json"
    if not file.exists():
        stop(f"{file} not found")
    project = json.loads(file.read_text())
    if not project.get("ha_version"):
        stop('ha-autotest.json needs "ha_version": the Home Assistant version of the live system')
    return folder, project


def config_files(config):
    """The files that are tested, as {path relative to the config folder: path}. Never secrets or databases."""
    found = {}
    for path in sorted(config.rglob("*")):
        relative = path.relative_to(config)
        parts = relative.parts
        if not path.is_file() or path.name == "secrets.yaml" or "__pycache__" in parts:
            continue
        if any(part.startswith(".") or part == RESULTS for part in parts):
            continue
        if parts[0] == "custom_components" or path.suffix in CONFIG_SUFFIXES:
            found[relative.as_posix()] = path
    return found


def fake_secrets(files, given):
    """Stand-ins for every `!secret` name. The real secrets.yaml is never read."""
    names = set()
    for path in files.values():
        if path.suffix in (".yaml", ".yml"):
            names.update(re.findall(r"!secret\s+([\w.-]+)", path.read_text(errors="replace")))
    return "".join(f"{name}: {json.dumps(given.get(name, 'placeholder'))}\n" for name in sorted(names)) or "{}\n"


def archive(folder, project, config):
    """Everything the container gets, as a tar stream. The container sees copies, never the originals."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        def text(name, content):
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), int(time.time())
            tar.addfile(info, io.BytesIO(data))

        def tree(source, name):
            for path in sorted(source.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and not path.name.startswith("."):
                    tar.add(path, f"{name}/{path.relative_to(source).as_posix()}", recursive=False)

        files = config_files(config)
        if "configuration.yaml" not in files:
            stop(f"{config} has no configuration.yaml")
        for name, path in files.items():
            tar.add(path.resolve(), f"config/{name}", recursive=False)
        text("config/secrets.yaml", fake_secrets(files, project.get("fake_secrets", {})))
        tests = folder / project.get("tests", "tests")
        if not tests.is_dir():
            stop(f"no tests folder at {tests}")
        tree(tests, "tests")
        for name in project.get("data", []):
            source = folder / name
            if not source.is_file():
                stop(f"data file {source} not found")
            tar.add(source, f"data/{source.name}")
        tree(ENGINE / "ha_autotest", "engine/ha_autotest")
        # Newer Home Assistant releases must be imported before anything imports httpx. This file runs at the
        # start of every Python process in the container, test workers included.
        text("engine/sitecustomize.py", "import homeassistant  # noqa: F401\n")
        text("project.json", json.dumps({**project, "work": "/tmp/work"}))
        text("pytest.ini", PYTEST_INI)
        text("conftest.py", "from ha_autotest.fixtures import *  # noqa: F401,F403\n")
    return buffer.getvalue()


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], capture_output=True, text=True, **kwargs)


def ensure_docker(allow_download):
    if not shutil.which("docker"):
        stop("the docker command is not installed")
    if docker("info").returncode == 0:
        return
    if not shutil.which("colima"):
        stop("Docker is not running")
    if (Path.home() / ".colima" / "default").exists():
        command = ["colima", "start"]
    elif allow_download:
        # No folders of this computer are visible in the new VM: files are copied into each container.
        command = ["colima", "start", "--mount", "none", "--cpus", "4", "--memory", "4"]
    else:
        stop("no Colima VM yet. Creating one downloads a VM image: ask the user, then use `build --yes`")
    print("Starting Colima...", flush=True)
    if subprocess.run(command).returncode != 0:
        stop("Colima did not start")


def image_versions(image):
    code = "import sys; from homeassistant.const import __version__ as v; print(v, '%d.%d.%d' % sys.version_info[:3])"
    result = docker("run", "--rm", "--network", "none", image, "python", "-W", "ignore", "-c", code)
    if result.returncode != 0:
        stop(f"cannot read the Home Assistant version in image {image}: {result.stderr.strip()[-300:]}")
    return result.stdout.split()[-2:]


def run_once(folder, project, config, image, version, label, jumps, workers, extra, notes):
    """One test run: streams status to the results folder and returns {"states", "sim", "exit"}."""
    results = folder / RESULTS
    results.mkdir(exist_ok=True)
    (results / ".gitignore").write_text("*\n")
    status = results / "status.jsonl"
    payload = archive(folder, project, config)
    name = project.get("name", folder.name)
    run = {"states": {}, "sim": {}, "exit": 1}
    started = time.time()
    with status.open("w") as out, (results / f"run-{label.replace(' ', '-') or 'tests'}.log").open("w") as log:
        def row(**values):
            out.write(json.dumps(values) + "\n")
            out.flush()

        row(type="run", run=f"{started:.3f}", project=name, label=label, version=version)
        for note in notes:
            row(type="note", text=note)
        print(f"\n== {name} {label}: {version}", flush=True)
        command = ["docker", "run", "-i", "--rm", "--network", "none", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "-e", "PYTHONUNBUFFERED=1",
                   "-e", "PYTHONPATH=/tmp/work/engine", "-e", f"HA_AUTOTEST_JUMPS={int(jumps)}", image,
                   "sh", "-c", 'mkdir -p /tmp/work && tar --no-same-owner -xf - -C /tmp/work && cd /tmp/work && '
                   'exec python -m pytest "$@"', "pytest", "-n", workers, *extra]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            process.stdin.write(payload)
            process.stdin.close()
            tail = []
            for raw in process.stdout:
                line = raw.decode(errors="replace")
                log.write(line)
                if MARKER not in line:
                    tail = (tail + [line.rstrip()])[-30:]
                    continue
                try:
                    event = json.loads(line.split(MARKER, 1)[1])
                except ValueError:
                    continue
                if event.get("type") == "sim":
                    run["sim"][event.pop("id")] = event
                    continue
                row(**event)
                if event.get("type") == "collected":
                    for test in event["tests"]:
                        run["states"].setdefault(test, "waiting")
                elif event.get("type") == "test":
                    run["states"][event["id"]] = event["state"]
                    if event["state"] != "running":
                        message = event.get("message") or ""
                        print(f"{event['state']:8} {event['id']}  {message[:200]}".rstrip(), flush=True)
            run["exit"] = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
            if run["exit"] != 0 and not any(s in ("failed", "xpass") for s in run["states"].values()):
                note = "The run stopped without a failed test. Last output: " + " / ".join(tail[-4:])
                row(type="note", text=note[:600])
                print("\n".join(tail), flush=True)
            row(type="end", exit=run["exit"], seconds=round(time.time() - started, 1))
    counts = {}
    for state in run["states"].values():
        counts[state] = counts.get(state, 0) + 1
    print(f"== {label or 'run'}: {counts or 'no tests'} in {time.time() - started:.0f} s, exit {run['exit']}", flush=True)
    return run


def test(args, extra):
    folder, project = load_project(args.project)
    live = args.ha_version or project["ha_version"]
    image = args.image or f"ha-autotest:{live}"
    ensure_docker(False)
    if docker("image", "inspect", image).returncode != 0:
        stop(f"test image {image} does not exist. Building it downloads software: ask the user, then run "
             f"`run.py build {args.project} --yes`")
    found, python = image_versions(image)
    notes = []
    if found != live:
        if not args.allow_version_mismatch:
            stop(f"the image has Home Assistant {found}, the live system {live}. Build a matching image, or ask the "
                 "user before using --allow-version-mismatch")
        notes.append(f"VERSION MISMATCH: tested on Home Assistant {found}, the live system runs {live}.")
        print(notes[0])
    version = f"Home Assistant {found} (live {live}), Python {python}"
    config = (folder / project.get("config", "config")).resolve()

    plans = [("", config, not args.no_jumps)]
    compared = None
    if args.compare_jumps:
        plans, compared = [("with jumps", config, True), ("without jumps", config, False)], "jumps"
    elif args.against:
        variant = Path(args.against).resolve()
        plans = [("current", config, not args.no_jumps), ("variant", variant, not args.no_jumps)]
        compared = "variant"
    runs = [(label, run_once(folder, project, source, image, version, label, jumps, args.workers, extra, notes))
            for label, source, jumps in plans]

    differences = compare(runs[0][1], runs[1][1]) if compared else None
    results = folder / RESULTS
    (results / "sim.json").write_text(json.dumps({label or "run": run for label, run in runs}, indent=1))
    (results / "risk.md").write_text(risk_assessment(version, runs, compared, differences))
    if differences is not None:
        print(f"\n{len(differences)} differences between the two runs")
        for line in differences[:40]:
            print("  " + line)
    print(f"\nResults: {results}\nRisk assessment: {results / 'risk.md'}")
    failed = any(run["exit"] != 0 for _, run in runs)
    sys.exit(1 if failed or (compared == "jumps" and differences) else 0)


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def resolve(version):
    """The test package release that pins this Home Assistant version, and the Python it needs."""
    wanted = re.search(r"(\d+)\.(\d+)", fetch(f"https://pypi.org/pypi/homeassistant/{version}/json")
                       ["info"]["requires_python"] or "")
    python = f"{wanted[1]}.{wanted[2]}" if wanted else None
    releases = fetch(f"https://pypi.org/pypi/{PACKAGE}/json")["releases"]
    newest = sorted(releases, key=lambda v: [int(n) for n in re.findall(r"\d+", v)], reverse=True)
    for release in newest[:80]:
        needs = fetch(f"https://pypi.org/pypi/{PACKAGE}/{release}/json")["info"]["requires_dist"] or []
        pins = [n for n in needs if re.match(r"homeassistant\s*==", n)]
        if pins and pins[0].split("==")[1].split(";")[0].strip() == version:
            return {"ha_version": version, "python": python, "package": release, "exact": True}
    return {"ha_version": version, "python": python, "package": None, "exact": False, "newest": newest[0]}


def build(args):
    folder, project = load_project(args.project)
    version = args.ha_version or project["ha_version"]
    requirements = []
    components = folder / project.get("config", "config") / "custom_components"
    for manifest in sorted(components.glob("*/manifest.json")):
        requirements += json.loads(manifest.read_text()).get("requirements", [])
    if not args.yes:
        stop(f"building ha-autotest:{version} downloads the python base image, {PACKAGE}, Home Assistant {version}"
             f"{' and ' + ', '.join(requirements) if requirements else ''}. Ask the user, then add --yes")
    ensure_docker(True)
    found = resolve(version)
    package, override = found["package"], ""
    if not found["exact"]:
        if not args.force_version:
            stop(f"no release of {PACKAGE} pins Home Assistant {version} (newest is {found['newest']}). Do not use "
                 "another version silently: ask the user. --force-version tries installing that exact version "
                 "beside the newest package (not an official combination)")
        package, override = found["newest"], version
    command = ["docker", "build", "-t", f"ha-autotest:{version}",
               "--build-arg", f"PYTHON={found['python']}", "--build-arg", f"PACKAGE={package}",
               "--build-arg", f"HA_OVERRIDE={override}", "--build-arg", f"EXTRA={' '.join(requirements)}", "-"]
    with (ENGINE / "Dockerfile").open("rb") as dockerfile:
        sys.exit(subprocess.run(command, stdin=dockerfile).returncode)


def checks(version):
    """What the tests need, as [(name, present, how to get it)]."""
    mac = sys.platform == "darwin"
    docker_found = bool(shutil.which("docker"))
    running = docker_found and docker("info").returncode == 0
    rows = [("Docker command", docker_found, "brew install docker" if mac else
             "install Docker Engine: https://docs.docker.com/engine/install/")]
    if mac:
        colima = bool(shutil.which("colima"))
        if not running:  # another Docker, such as Docker Desktop, would do as well
            rows.append(("Colima", colima, "brew install colima"))
            rows.append(("container VM", (Path.home() / ".colima" / "default").exists(),
                         "downloads a VM image; created without access to your folders"))
    rows.append(("Docker running", running, "started when needed" if mac else "start the Docker service"))
    if version:
        image = running and docker("image", "inspect", f"ha-autotest:{version}").returncode == 0
        rows.append((f"test image ha-autotest:{version}", image if running else None,
                     "downloads Python, Home Assistant and its test helpers (an image of about 2 GB)"))
    return rows


def setup(args):
    """The installer. Without --yes it only reports."""
    version = args.ha_version
    if args.project:
        version = version or load_project(args.project)[1]["ha_version"]
    rows = checks(version)
    for name, present, how in rows:
        state = "ok" if present else "unknown" if present is None else "missing"
        print(f"{state:8} {name}" + ("" if present else f"  ({how})"))
    if all(present for _, present, _ in rows):
        print("Everything needed is present.")
        return
    if not args.yes:
        stop("nothing was changed. Ask the user, then run setup again with --yes")
    if sys.platform == "darwin":
        wanted = [tool for tool in ("docker", "colima") if not shutil.which(tool)]
        if "colima" in wanted and shutil.which("docker") and docker("info").returncode == 0:
            wanted.remove("colima")  # Docker already runs without it
        if wanted:
            if not shutil.which("brew"):
                stop("Homebrew is needed and is not installed. Install it yourself from https://brew.sh, "
                     "then run setup again")
            if subprocess.run(["brew", "install", *wanted]).returncode != 0:
                stop(f"brew install {' '.join(wanted)} failed")
    elif not shutil.which("docker"):
        stop("install Docker Engine yourself (https://docs.docker.com/engine/install/); setup does not use sudo")
    ensure_docker(True)
    if args.project and docker("image", "inspect", f"ha-autotest:{version}").returncode != 0:
        build(args)  # ends the program with the build's exit code
    print("Setup is complete.")


def drift(args):
    folder, project = load_project(args.project)
    local = config_files((folder / project.get("config", "config")).resolve())
    live = config_files(Path(args.live).resolve())
    lines = [f"differs: {n}" for n in sorted(local.keys() & live.keys()) if local[n].read_bytes() != live[n].read_bytes()]
    lines += [f"only in the config under test: {n}" for n in sorted(local.keys() - live.keys())]
    lines += [f"only live: {n}" for n in sorted(live.keys() - local.keys())]
    print("\n".join(lines) or f"All {len(local)} files match the live copy.")
    sys.exit(1 if lines else 0)


def main(argv):
    extra = []
    if "--" in argv:
        index = argv.index("--")
        argv, extra = argv[:index], argv[index + 1:]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("test")
    one.add_argument("project")
    one.add_argument("--image")
    one.add_argument("--ha-version", help="the live version, when it differs from ha-autotest.json")
    one.add_argument("--allow-version-mismatch", action="store_true")
    one.add_argument("-n", "--workers", default="auto")
    mode = one.add_mutually_exclusive_group()
    mode.add_argument("--no-jumps", action="store_true")
    mode.add_argument("--compare-jumps", action="store_true")
    mode.add_argument("--against", help="a second config folder, tested with the same tests")
    two = commands.add_parser("resolve")
    two.add_argument("version")
    three = commands.add_parser("build")
    three.add_argument("project")
    three.add_argument("--ha-version")
    three.add_argument("--yes", action="store_true")
    three.add_argument("--force-version", action="store_true")
    five = commands.add_parser("setup")
    five.add_argument("project", nargs="?")
    five.add_argument("--ha-version")
    five.add_argument("--yes", action="store_true")
    five.add_argument("--force-version", action="store_true")
    four = commands.add_parser("drift")
    four.add_argument("project")
    four.add_argument("--live", required=True)
    args = parser.parse_args(argv)
    if args.command == "test":
        test(args, extra)
    elif args.command == "resolve":
        print(json.dumps(resolve(args.version)))
    elif args.command == "build":
        build(args)
    elif args.command == "setup":
        setup(args)
    else:
        drift(args)


if __name__ == "__main__":
    main(sys.argv[1:])
