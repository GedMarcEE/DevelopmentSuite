#!/usr/bin/env python3
"""Deploy the DevelopmentSuite without exposing the private upload gateway."""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import time
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
HOST = "root@164.90.236.114"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=12"]
BOMS = ["Versioner", "StandaloneBOM", "TestLayoutBOM", "SwaggerBOM",
        "JBossBOM", "JakartaBOM", "HibernateBOM", "GoogleBOM", "FasterXMLBOM",
        "ApacheBOM", "ApacheCXFBOM", "SmallRyeBOM", "VertxBOM"]
def reactor(*profiles):
    # Maven 4 requires optional profile selectors after excluding the root
    # aggregator; explicitly select only its actual subprojects.
    root = ET.parse(ROOT / "pom.xml").getroot()
    namespace = {"m": root.tag.split("}")[0][1:]}
    by_profile = {
        p.findtext("m:id", namespaces=namespace):
        [x.text for x in p.findall("m:subprojects/m:subproject", namespace)]
        for p in root.findall("m:profiles/m:profile", namespace)
    }
    projects = [path for profile in profiles for path in by_profile[profile]]
    if not projects or any(not (ROOT / path / "pom.xml").is_file() for path in projects):
        raise SystemExit("Missing Maven subproject in selected reactor")
    return ["-P" + ",".join("?" + p for p in profiles), "-pl", ",".join(projects)]

STAGES = [
    *[["-f", f"GuicedEE/bom/{name}/pom.xml"] for name in BOMS],
    ["-f", "GuicedEE/bom/pom.xml"],
    ["-f", "GuicedEE/parent/pom.xml"],
    reactor("guicedee", "services", "entityassist"),
    ["-f", "JWebMP/bom/pom.xml"],
    ["-f", "JWebMP/parent/pom.xml"],
    reactor("jwebmp"),
    reactor("activity-master"),
]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="show commands without building or connecting")
    parser.add_argument("--github", action="store_true", help="use existing GitHub Packages distributionManagement instead")
    parser.add_argument("--connection-test", action="store_true", help="check private publishing tunnel without publishing")
    parser.add_argument("maven_args", nargs=argparse.REMAINDER, help="additional Maven options after --")
    args = parser.parse_args()
    extra = args.maven_args
    if extra and extra[0] == "--":
        extra = extra[1:]
    # Do not let caller options replace the chosen repositories, profiles or credentials.
    reserved = ("altdeploymentrepository", "altreleasedeploymentrepository",
                "altsnapshotdeploymentrepository", "maven.deploy.skip", "central.publishing.skip")
    if any(any(k in x.lower() for k in reserved) for x in extra):
        parser.error("deployment routing is controlled by this launcher")
    if args.github and args.connection_test:
        parser.error("--connection-test is for guiced.net only")
    mvn = shutil.which("mvn") or ("mvn.cmd" if os.name == "nt" else "mvn")
    env = os.environ.copy()
    tunnel = None
    try:
        base = "http://127.0.0.1:<tunnel-port>"
        if not args.github and not args.dry_run:
            settings = Path.home() / ".m2" / "settings.xml"
            if not settings.exists() or not any(
                e.text == "guicednet" for e in ET.parse(settings).getroot().iter()
                if e.tag.split("}")[-1] == "id"
            ):
                raise SystemExit("Missing guicednet server in ~/.m2/settings.xml; configure the dedicated publisher first.")
            if not env.get("MAVEN_GUICEDNET_TOKEN"):
                env["MAVEN_GUICEDNET_TOKEN"] = subprocess.check_output(
                    SSH + [HOST, "cat /mnt/volume_fra1_01/reposilite/publisher.secret"],
                    text=True).strip()
            if not env["MAVEN_GUICEDNET_TOKEN"]:
                raise SystemExit("Missing publisher token")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            tunnel = subprocess.Popen(SSH + ["-o", "ExitOnForwardFailure=yes",
                "-N", "-T", "-L", f"127.0.0.1:{port}:127.0.0.1:8085", HOST])
            for _ in range(40):
                if tunnel.poll() is not None:
                    raise SystemExit("SSH tunnel exited")
                try:
                    with urllib.request.urlopen(base + "/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                raise SystemExit("Private publishing gateway did not become healthy")
        if args.connection_test:
            print("Private guiced.net publishing gateway:", "planned" if args.dry_run else "healthy")
            return
        routing = ["-Dcentral.publishing.skip=true", "-Dmaven.deploy.skip=false"]
        if not args.github:
            routing += [f"-DaltDeploymentRepository=guicednet::{base}/releases",
                        f"-DaltReleaseDeploymentRepository=guicednet::{base}/releases",
                        f"-DaltSnapshotDeploymentRepository=guicednet::{base}/snapshots"]
            print("Publishing to maven.guiced.net: snapshots and releases by artifact version", flush=True)
        else:
            print("Publishing to existing GitHub Packages repositories", flush=True)
        for stage in STAGES:
            cmd = [mvn, "-B", "-ntp", "clean", "deploy", *stage, "-DskipTests",
                   "-Dmaven.consumer.pom=false", "-Daether.syncContext.named.factory=noop",
                   "-U", *extra, *routing]
            if args.dry_run:
                print(shlex.join(cmd))
            else:
                subprocess.run(cmd, cwd=ROOT, env=env, check=True)
    finally:
        if tunnel is not None:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=5)
            except subprocess.TimeoutExpired:
                tunnel.kill()
                tunnel.wait()

if __name__ == "__main__":
    main()
