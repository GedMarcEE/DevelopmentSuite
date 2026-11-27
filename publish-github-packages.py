"""Publish a prepared GuicedEE Maven release to the shared GitHub registry."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET


REGISTRY = 'https://maven.pkg.github.com/guicedee/packages'
DEPLOY = 'org.apache.maven.plugins:maven-deploy-plugin:3.2.0:deploy-file'
RELEASE_VERSION = re.compile(r'\d+(?:[._-][A-Za-z0-9]+)*')


def registry_opener(settings):
    root = ET.parse(settings).getroot()
    for element in root.iter():
        element.tag = element.tag.split('}')[-1]
    server = root.find("servers/server[id='github']")
    if server is None:
        raise ValueError('Maven settings must contain a github server')

    def credential(field):
        value = server.findtext(field, '')
        if value.startswith('${env.') and value.endswith('}'):
            value = os.environ.get(value[6:-1], '')
        if not value or value.startswith('{'):
            raise ValueError(f'Set github {field} in Maven settings or reference an environment variable')
        return value

    passwords = urllib.request.HTTPPasswordMgrWithPriorAuth()
    passwords.add_password(None, REGISTRY, credential('username'), credential('password'),
                           is_authenticated=True)
    return urllib.request.build_opener(urllib.request.HTTPBasicAuthHandler(passwords))


def batches(manifest, version):
    if not RELEASE_VERSION.fullmatch(version) or version.upper().endswith('SNAPSHOT'):
        raise ValueError('Expected a Maven release version')
    coordinates = set()
    for name, batch in json.loads(manifest.read_text(encoding='utf-8')).items():
        checksums = {item['path']: item['sha256'] for item in batch['files']}
        components = []
        for row in batch['components']:
            group, artifact = row['groupId'], row['artifactId']
            packaging = row['packaging']
            if (row['version'] != version or packaging not in ('pom', 'jar')
                    or not re.fullmatch(r'[\w-]+(?:\.[\w-]+)*', group)
                    or not re.fullmatch(r'[a-z0-9_-]+(?:\.[a-z0-9_-]+)*', artifact)
                    or (group, artifact) in coordinates):
                raise ValueError(f'Invalid or duplicate release coordinate {group}:{artifact}')
            coordinates.add((group, artifact))
            stem = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}"
            paths = [stem + '.pom']
            if packaging == 'jar':
                paths += [stem + suffix for suffix in ('.jar', '-sources.jar', '-javadoc.jar')]
            files = {}
            for relative in paths:
                local = manifest.parent / name / relative
                expected = checksums.pop(relative)
                with local.open('rb') as stream:
                    if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                        raise ValueError(f'Release checksum mismatch for {local}')
                files[relative] = (local, expected)
            components.append((row, files))
        if checksums:
            raise ValueError(f'Unrecognized artifacts in release batch {name}')
        yield name, components
    if not coordinates:
        raise ValueError('Release manifest is empty')


def missing_files(opener, files):
    missing = []
    for relative, (_, expected) in files.items():
        try:
            with opener.open(f'{REGISTRY}/{relative}', timeout=120) as response:
                actual = hashlib.file_digest(response, 'sha256').hexdigest()
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            missing.append(relative)
            continue
        if actual != expected:
            raise ValueError(f'GitHub Packages checksum mismatch for {relative}')
    return missing


def publish(component, settings, verify_only):
    row, files = component
    coordinate = ':'.join(row[key] for key in ('groupId', 'artifactId', 'version'))
    opener = registry_opener(settings)
    missing = missing_files(opener, files)
    if not missing:
        print(f'Verified {coordinate}', flush=True)
        return
    if verify_only:
        raise ValueError(f'Missing from GitHub Packages: {", ".join(missing)}')

    paths = [path for path, _ in files.values()]
    pom = paths[0]
    command = [
        shutil.which('mvn') or 'mvn', '-B', '-ntp', '-N', '-s', str(settings), DEPLOY,
        '-DrepositoryId=github', f'-Durl={REGISTRY}', '-Dmaven.deploy.skip=false',
        '-DgeneratePom=false', '-DretryFailedDeploymentCount=3',
        f'-DgroupId={row["groupId"]}', f'-DartifactId={row["artifactId"]}',
        f'-Dversion={row["version"]}', f'-Dpackaging={row["packaging"]}',
        f'-DpomFile={pom}', f'-Dfile={paths[1] if len(paths) > 1 else pom}',
    ]
    if len(paths) > 1:
        command += [f'-Dsources={paths[2]}', f'-Djavadoc={paths[3]}']
    result = subprocess.run(command, cwd=Path(__file__).resolve().parent,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    missing = missing_files(opener, files)
    if missing:
        raise RuntimeError(f'{coordinate} is missing {", ".join(missing)}\n{result.stdout}')
    print(f'Published and verified {coordinate}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--settings', type=Path, default=Path.home() / '.m2/settings.xml')
    parser.add_argument('--jobs', type=int, choices=range(1, 9), default=4, metavar='1-8')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    settings = args.settings.resolve()
    registry_opener(settings)
    release = list(batches(args.manifest.resolve(), args.version))
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        for name, components in release:
            print(f'{name}: {len(components)} components', flush=True)
            for _ in workers.map(lambda component: publish(component, settings, args.verify_only),
                                 components):
                pass
    print(f'Verified {sum(len(components) for _, components in release)} components '
          f'for GuicedEE {args.version} in GitHub Packages.')


if __name__ == '__main__':
    main()
