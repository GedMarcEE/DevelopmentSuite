# Native executable verification

Each scenario supplies a JVM build, native-image build, and launch assertion. On Linux, the runner executes each command in a private workspace with a deadline and terminates its process group. A stage failure skips later dependent stages. The cleanup command runs even when the build or launch fails. The workspace is removed at the end of the run.

## Run the controls

Use the pinned GraalVM and candidate build in the [toolchain smoke instructions](../native-toolchain/README.md). The following commands start with a clean recursive checkout at the revision in [candidate.txt](../native-toolchain/candidate.txt). The candidate build exports the Guiced client JAR for the controls.

```sh
tools/native-toolchain/verify.sh /path/to/disposable-candidate candidate-evidence --export-client
tools/native-toolchain/install-graal.sh .verification-graalvm
tools/native-verification/control/check-controls.sh \
  candidate-evidence/guiced-client.jar "$(cat tools/native-toolchain/candidate.txt)" \
  .verification-graalvm verification-evidence
tools/native-verification/control/check-metadata.sh \
  candidate-evidence/guiced-client.jar "$(cat tools/native-toolchain/candidate.txt)" \
  .verification-graalvm metadata-evidence
```

The positive control exercises the candidate's `Pair` through the JVM and a compiled native executable. The second control requires an impossible output marker and checks that verification fails at the launch assertion after both builds pass. The metadata control uses a runtime method name with exact reachability metadata. The first native image must reject reflective `Pair#getKey()` access with exit 172 and a `MissingReflectionRegistrationError`. Restoring that one method registration must make the same lookup pass. The [hosted workflow](../../.github/workflows/native-verification.yml) uploads the logs, artifact hashes and cleanup results for all controls.

## Define a scenario

Copy [pair.json](control/pair.json) and change the commands, expected output, artifact paths, and timeouts. Stage commands are argument arrays and run inside a new temporary directory. Build stages must declare an artifact path inside that directory. A launch must assert a substring of output and an exit status, zero by default. Use an assertion script for scenarios that require HTTP or other protocol checks. Add an optional `cleanup` command for resources the scenario itself starts.

```sh
python3 -B tools/native-verification/run.py scenario.json \
  --input /path/to/pinned-artifact --revision "$(cat tools/native-toolchain/candidate.txt)" \
  --graalvm /path/to/graalvm --evidence new-evidence-directory
```

The runner provides `NATIVE_INPUT`, `NATIVE_CANDIDATE_REVISION` and `NATIVE_SCENARIO_DIR`. Start test services on loopback with leased ports. A fixture wrapper can allocate a port, start a service, run the verifier with `--env FIXTURE_PORT`, and tear down the service on exit. Use a separate evidence directory per scenario. Explicitly forwarded environment values and credentials embedded in URLs are redacted from logs. Use disposable fixture credentials and keep production secrets outside scenario arguments.

Retained `result.json` and stage logs record the run ID, candidate and input digest, commands, native builder version, exit statuses, timeouts, assertion, artifact digests and cleanup. Build outputs remain in the temporary workspace until cleanup.

## Inventory packaged Native Image metadata

The hosted workflow uploads `input/native-metadata-inventory.json` with
`input/runtime-dependencies.txt` and `input/sha256.txt`. With `--export-client`,
the smoke build inventories the runtime dependency JARs Maven copies into its
scratch `lib/` directory before cleanup. These are the JARs loaded through
`lib/*` on the JVM smoke classpath. Match each inventory entry to its
`lib/<filename>` line in `sha256.txt` by filename and hash. The dependency
tree supplies the Maven coordinates and relationships. The smoke application
JAR is the other classpath entry and has its own checksum in `sha256.txt`.

For a manual inventory, pass the exported candidate JAR and any local
dependency JARs copied from a resolved workload classpath. The command uses
Python 3's standard library and runs offline.

```sh
python3 -B tools/native-verification/inventory.py \
  candidate-evidence/guiced-client.jar /path/to/workload/provider.jar \
  > native-metadata-inventory.json
```

The JSON lists each input by filename and SHA-256, including archives with
an empty resource list. Archives are sorted by filename and digest, so
reordering inputs produces the same report. The digest distinguishes
same-named archives with different contents. Resource paths retain the full
`META-INF/native-image/` prefix and any provider subdirectories, including
paths to unified reachability metadata and legacy configuration files.

Each `native-image.properties` resource includes the explicit
`--initialize-at-build-time` and `--initialize-at-run-time` arguments found in
its `Args` property. The inventory reports those flags as written, without
expanding placeholders or resolving precedence between sources. Effective
configuration also depends on builder defaults, command-line options, Java
feature registrations, and externally supplied metadata. Issue #24 tracks
verification of that configuration against the pinned builder and workload.
