#!/usr/bin/env bash
set -euo pipefail

javac -cp "$NATIVE_INPUT" -d classes "$NATIVE_SCENARIO_DIR/PairControl.java"
jar --create --file control.jar -C classes .
java -cp "control.jar:$NATIVE_INPUT" PairControl
