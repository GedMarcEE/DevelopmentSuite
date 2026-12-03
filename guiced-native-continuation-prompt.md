# Continue Guiced Native Image verification from Angeloft

Start in the DevSuite checkout on Angeloft. The maintainer approved publishing the fixed `com.jwebmp.plugins:java-generator:2.0.3-SNAPSHOT` to the existing GuicedEE snapshots repository. Publish and verify that artifact first, finish [JWebMP Examples PR #67](https://github.com/JWebMP/Examples/pull/67), then continue the remaining native-image issues through [DevelopmentSuite #27](https://github.com/GuicedEE/DevelopmentSuite/issues/27) and [#18](https://github.com/GuicedEE/DevelopmentSuite/issues/18). Refresh GitHub issue and PR states when you start. The snapshot upload was still pending at this December 3, 2026 handoff.

## 1. Build and publish the Java Generator snapshot

Use Angeloft's installed publisher, Maven 4.0.0-rc-5 or newer, and JDK 25. Keep the JWebMP parent at the relative path required by the generator POM. Use the configured Git identity for the private source checkout. The generator passed 49 tests on Metatron. [Build receipt](https://github.com/JWebMP/Examples/pull/67#issuecomment-7380571729) · [Angeloft publisher instructions](./GUICEDNET-PUBLISHING.md)

Run the following in one Bash session. Before invoking the publisher, check the public metadata in step 2. If another run already published this fix, verify that download against the freshly built class and reuse the timestamp.

```bash
set -euo pipefail
stage=$(mktemp -d)
mkdir -p "$stage/JWebMP/plugins"
gh repo clone JWebMP/Parent "$stage/JWebMP/parent"
git -C "$stage/JWebMP/parent" checkout --detach 15ae5933a59be363a0b8fbc52175f790553f8a74
gen="$stage/JWebMP/plugins/java-generator"
gh repo clone JWebMP/JavaGenerator "$gen"
git -C "$gen" checkout --detach d180887e36f20ab7ac238469c955b2b6c9d1d963
mvn -B -ntp -Dguiced.version=2.7.0-SNAPSHOT -f "$gen/pom.xml" clean verify
```

If publication is outstanding, run these two commands. The launcher chooses the snapshot destination from the project version and uses Angeloft's existing publisher identity. This approval covers the generator module alone.

```bash
~/bin/mvn-guicednet --connection-test
~/bin/mvn-guicednet -f "$gen/pom.xml" -Dguiced.version=2.7.0-SNAPSHOT
```

## 2. Verify the public download and update PR #67

Use the unique timestamp from the deployment log and verify it against public metadata. The older generator snapshot `2.0.3-20261129.205345-2` predates the fix. If the metadata still points to that build immediately after upload, recheck metadata before retrying publication. The following reads the public repository, checks both files, and emits the manifest row only after the downloaded class matches the locally built one. Keep the timestamp, hashes and public URLs in the PR evidence.

```bash
base=https://maven.guiced.net/snapshots/com/jwebmp/plugins/java-generator/2.0.3-SNAPSHOT
curl -fsSL "$base/maven-metadata.xml" -o "$stage/metadata.xml"
snapshot=$(python3 - "$stage/metadata.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET
entries = ET.parse(sys.argv[1]).findall(".//{*}snapshotVersion")
values = {e.findtext("{*}extension"): e.findtext("{*}value")
          for e in entries if not e.findtext("{*}classifier")}
if not values.get("jar") or values["jar"] != values.get("pom"):
    sys.exit("Public binary and POM timestamps do not yet match")
print(values["jar"])
PY
)
test "$snapshot" != 2.0.3-20261129.205345-2
for ext in jar pom; do
    curl -fsSL "$base/java-generator-$snapshot.$ext" -o "$stage/download.$ext"
done
jar --describe-module --file "$stage/download.jar"
class=com/jwebmp/java/generator/ComponentCapture.class
unzip -p "$stage/download.jar" "$class" > "$stage/download.class"
test -s "$stage/download.class"
cmp "$stage/download.class" "$gen/target/classes/$class"
jar_sha=$(sha256sum "$stage/download.jar" | cut -d' ' -f1)
pom_sha=$(sha256sum "$stage/download.pom" | cut -d' ' -f1)
printf 'java-generator %s %s %s\n' "$snapshot" "$jar_sha" "$pom_sha" > "$stage/generator-row.txt"
cat "$stage/generator-row.txt"
```

1. Clone `JWebMP/Examples` into a fresh directory. Start from [the prepared integration commit](https://github.com/JWebMP/Examples/commit/77416521a9ba5281486e8df6a783d0e5d3851366) on `codex/integrate-generator`. It combines the original PR with the Angular and RabbitMQ changes and installs checksum-pinned public artifacts into the clean CI Maven repository.
2. Add the verified row to `tools/generator-snapshots.txt`. Keep exactly one row each for `java-generator-client` and `java-generator`. The existing client pin is intentional. Preserve the candidate provenance in the PR.
3. Fetch the latest `origin/master` and `origin/example/generated-assets`, and integrate outstanding changes from both. Run `tools/verify-reactor.sh "$stage/reactor-evidence"` from the Examples checkout with GraalVM JDK 25 and the runner prerequisites described in the repo. Retain the generated source compile/run, testlib, Angular and RabbitMQ checks. Record the exact candidate and test results.
4. Commit the pin, verify `git merge-base --is-ancestor origin/example/generated-assets HEAD`, then push normally to `HEAD:refs/heads/example/generated-assets` to update the existing PR. Watch the hosted reactor and required checks through completion. Link the public artifact hashes and hosted run on PR #67. After merge, verify the state of #8 and #58. Review #59 and #60 individually against their acceptance criteria.

## 3. Resume the remaining native-image issues

| Work | Checkpoint and next action |
| --- | --- |
| GuicedEE examples | All 67 catalog targets have Linux x86_64 native and jlink receipts across successive revisions. The repository had zero open issues. Use the catalog as evidence when reconciling the frozen candidate. [Catalog receipt](https://github.com/GuicedEE/Examples/issues/14#issuecomment-7377144842) · [Merged ledger](https://github.com/GuicedEE/Examples/pull/97) |
| Services wrappers | The shared consumer exercised 11 families. The Jakarta, MicroProfile and Google family issues closed. Resume the [format and browser-agent branch](https://github.com/GuicedEE/Services/commit/421846cbff721d7fc2e684d479de33f0d5462be9). Metatron produced passing JVM and native receipts for the `formats` and `agents` cases with the OpenPDF module fix. Reproduce them using `verification/native-consumers/README.md`, attach the receipts to a focused PR, and check #134, #140, #148, #151 and #152 separately. Continue with the open family dependencies. [Baseline](https://github.com/GuicedEE/Services/issues/165#issuecomment-7379217321) · [Latest merged wrapper work](https://github.com/GuicedEE/Services/pull/170) |
| JWebMP components | The five standalone licensed browser checks passed and #61 closed. The [opt-in Java gallery branch](https://github.com/JWebMP/Examples/commit/161527fb0e2503ccc3abbfabe75ed09abdf5e11e) builds. Its verifier stopped before the first JVM browser receipt. Diagnose the service startup and readiness signal, run the JVM and native browser checks with teardown, and use those receipts to assess #33 and #56. Continue the other open component tickets from their individual criteria. [Standalone fixtures and replay instructions](https://github.com/JWebMP/Examples/pull/69) |
| Licensed fixture inputs | Recreate `JWebMP/examples/.env.licensed-examples.local` on Angeloft only when needed. Verify `git check-ignore .env.licensed-examples.local` from the Examples checkout before writing. The approved Font Awesome Pro and Web Awesome Pro kits come from the GuicedEE website’s `WebsitePageConfigurator.java`. The AG Grid/Charts key and FullCalendar scheduler key come from UWE’s `UweEnterpriseLicense.java` and `SessionTimeSheets.java`. Use the names in the merged fixture runner. Keep values and vendor assets out of Git, logs and issue comments. |
| Entity Assist | All six native issues closed. The native consumer verified query, DTO and transaction behavior against PostgreSQL. [Merged change and receipts](https://github.com/Entity-Assist/EntityAssistNative/pull/7) |
| Activity Master | The native baseline, Core #2, Geography #1 and Group #1 closed. Use the live dependencies on [ActivityMasterNative #2](https://github.com/Activity-Master/ActivityMasterNative/issues/2) to select the next service. Record each service's JVM and native behavior. The classifier extraction already has a [receipt on #3](https://github.com/Activity-Master/ActivityMasterNative/issues/3#issuecomment-7379555157). The maintainer excluded Activity Master Tasks from this candidate. [Scope decision](https://github.com/GuicedEE/DevelopmentSuite/issues/35) |
| Cross-product candidate and release | [DevelopmentSuite #26](https://github.com/GuicedEE/DevelopmentSuite/issues/26#issuecomment-7377637755), [#29](https://github.com/GuicedEE/DevelopmentSuite/issues/29#issuecomment-7377235762) and [#30](https://github.com/GuicedEE/DevelopmentSuite/issues/30#issuecomment-7379217410) already have receipts. Reconcile all outstanding dependencies, select one frozen set of revisions, run the checks required by [#27](https://github.com/GuicedEE/DevelopmentSuite/issues/27) on that set, and present the evidence for the release decision on [#18](https://github.com/GuicedEE/DevelopmentSuite/issues/18). |

Use full generated module paths and the native executable for runtime claims. Disposable public vendor images are approved for the database and messaging fixtures. The [pinned fixture setup](https://github.com/GuicedEE/Examples/pull/93) and [IBM MQ round-trip](https://github.com/GuicedEE/Examples/pull/95) are available for replay. Close each remaining issue when its corresponding revision, run, and observed behavior are linked. At the end, report the live open issues, any external dependency, and the release owner's decision.
