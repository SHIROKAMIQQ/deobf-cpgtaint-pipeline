#!/usr/bin/env bash
# ============================================================
# setup_tools.sh
#
# Fetches and builds the two external tools at pinned versions:
#
#   tools/JSIMPLIFIER                    XingTuLab/JSIMPLIFIER   (npm install)
#   tools/replication_package_JSCodeSlicing   Nguyen et al. slicer source
#   tools/joern-cli                      Joern v4.0.436 release (same Joern
#                                        version as the slicer's build.sbt)
#   tools/astgen-<os>                    astgen v3.35.0 (same as slicer Dockerfile);
#                                        astgen-linux, astgen-linux-arm, astgen-macos
#                                        or astgen-macos-arm, picked from uname
#
# Then compiles Nguyen's taint_slicing sources + slicer_wrapper/PipelineMain.scala
# with the Scala 3.6.4 compiler bundled in joern-cli, so no sbt or Maven access
# is needed. Output:
#
#   slicer_wrapper/build/classes     compiled classes
#   slicer_wrapper/build/classpath.txt
#
# Re-running is safe; finished steps are skipped.
# ============================================================

set -euo pipefail

PIPELINE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_DIR="${TOOLS_DIR:-$PIPELINE_DIR/tools}"
BUILD_DIR="$PIPELINE_DIR/slicer_wrapper/build"

JOERN_VERSION="v4.0.436"
ASTGEN_VERSION="v3.35.0"

# ------------------------------------------------------------
# 0. Platform and prerequisites (Linux or macOS)
# ------------------------------------------------------------
OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS-$ARCH" in
	Linux-x86_64)           ASTGEN_NAME="astgen-linux" ;;
	Linux-aarch64|Linux-arm64) ASTGEN_NAME="astgen-linux-arm" ;;
	Darwin-arm64)           ASTGEN_NAME="astgen-macos-arm" ;;
	Darwin-x86_64)          ASTGEN_NAME="astgen-macos" ;;
	*) echo "Unsupported platform: $OS $ARCH" >&2; exit 1 ;;
esac
# Must match astgen_binary_name() in common.py.

missing=""
for cmd in git curl unzip java javac node npm python3; do
	command -v "$cmd" >/dev/null 2>&1 || missing="$missing $cmd"
done
if [ -n "$missing" ]; then
	echo "Missing required commands:$missing" >&2
	echo "See Pipeline/tests/synthetic/RUN_ON_MAC.md (macOS) or the README for how to install them." >&2
	exit 1
fi
JAVA_MAJOR="$(javac -version 2>&1 | grep -E '^javac ' | grep -Eo '[0-9]+' | head -1)"
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
if [ "${JAVA_MAJOR:-0}" -lt 21 ]; then echo "Need JDK 21 or newer (found javac $JAVA_MAJOR)." >&2; exit 1; fi
if [ "$NODE_MAJOR" -lt 20 ]; then echo "Need Node 20 or newer (found $NODE_MAJOR)." >&2; exit 1; fi
echo "[ok] $OS $ARCH, javac $JAVA_MAJOR, node $NODE_MAJOR, astgen binary: $ASTGEN_NAME"

# Pinned commits (record these in the paper's reproducibility section).
JSIMPLIFIER_REPO="https://github.com/XingTuLab/JSIMPLIFIER"
JSIMPLIFIER_COMMIT="eaa72ae63758957ac95b2f5e3391fefb96827987"
SLICER_REPO="https://github.com/MinhPham131204/replication_package_JSCodeSlicing"
SLICER_COMMIT="d54bf076795228aaadeb81c017be631d0a3494b8"

mkdir -p "$TOOLS_DIR" "$BUILD_DIR"
cd "$TOOLS_DIR"

clone_pinned() {
	local url="$1" dir="$2" commit="$3"
	if [ ! -d "$dir/.git" ]; then
		git clone "$url" "$dir"
	fi
	git -C "$dir" fetch --quiet origin "$commit" || true
	git -C "$dir" checkout --quiet "$commit"
	echo "[ok] $dir @ $(git -C "$dir" rev-parse --short HEAD)"
}

# ------------------------------------------------------------
# 1. JSimplifier
# ------------------------------------------------------------
clone_pinned "$JSIMPLIFIER_REPO" JSIMPLIFIER "$JSIMPLIFIER_COMMIT"
if [ ! -x JSIMPLIFIER/node_modules/.bin/tsx ]; then
	(
		cd JSIMPLIFIER
		# JSimplifier's package-lock.json resolves ~half its packages from
		# registry.npmmirror.com. The same tarballs are on registry.npmjs.org
		# and npm verifies them against the lockfile's integrity hashes, so
		# pointing at the main registry does not change what gets installed.
		# (-i.bak works with both GNU sed on Linux and BSD sed on macOS.)
		sed -i.bak 's#https://registry.npmmirror.com#https://registry.npmjs.org#g' package-lock.json
		rm -f package-lock.json.bak
		# gemini-js@1.0.2 is only on the mirror and is never imported by
		# JSimplifier's source (Gemini renaming uses @google/generative-ai).
		npm pkg delete dependencies.gemini-js
		npm install --no-audit --no-fund
	)
fi

# ------------------------------------------------------------
# 2. Nguyen et al. taint slicer (source only)
# ------------------------------------------------------------
clone_pinned "$SLICER_REPO" replication_package_JSCodeSlicing "$SLICER_COMMIT"

# ------------------------------------------------------------
# 3. Joern release + astgen
# ------------------------------------------------------------
if [ ! -d joern-cli/lib ]; then
	curl -fL -o joern-cli.zip \
		"https://github.com/joernio/joern/releases/download/$JOERN_VERSION/joern-cli.zip"
	# Only the JS frontend is needed; skipping the others saves ~1.5 GB.
	unzip -q joern-cli.zip -x \
		'*/frontends/c2cpg/*' '*/frontends/javasrc2cpg/*' '*/frontends/jimple2cpg/*' \
		'*/frontends/ghidra2cpg/*' '*/frontends/csharpsrc2cpg/*' '*/frontends/php2cpg/*' \
		'*/frontends/rubysrc2cpg/*' '*/frontends/gosrc2cpg/*' '*/frontends/kotlin2cpg/*' \
		'*/frontends/swiftsrc2cpg/*' '*/frontends/pysrc2cpg/*' || true
	rm -f joern-cli.zip
fi

if [ ! -x "$ASTGEN_NAME" ]; then
	curl -fL -o "$ASTGEN_NAME" \
		"https://github.com/joernio/astgen/releases/download/$ASTGEN_VERSION/$ASTGEN_NAME"
	chmod +x "$ASTGEN_NAME"
fi
# On Apple Silicon, macOS refuses to run a binary without a code signature
# ("Killed: 9"). If astgen won't start, give it a local ad-hoc signature.
if [ "$OS" = "Darwin" ] && ! "./$ASTGEN_NAME" --version >/dev/null 2>&1; then
	xattr -d com.apple.quarantine "$ASTGEN_NAME" 2>/dev/null || true
	codesign --force --sign - "$ASTGEN_NAME"
fi
echo "[ok] $ASTGEN_NAME $("./$ASTGEN_NAME" --version)"

# ------------------------------------------------------------
# 4. Compile slicer + wrapper
# ------------------------------------------------------------
JOERN="$TOOLS_DIR/joern-cli"
LIB_CP="$JOERN/lib/*:$JOERN/frontends/jssrc2cpg/lib/*"
CLASSES="$BUILD_DIR/classes"
STUB="$BUILD_DIR/stub"

# CodeSliceImplV2.scala has an unused import,
# org.checkerframework.checker.units.qual.s, which the slicer's sbt build
# gets transitively through Guava. joern-cli does not ship checker-qual, so
# compile a one-class stub instead of editing the slicer's source.
mkdir -p "$STUB/src/org/checkerframework/checker/units/qual" "$STUB/classes"
cat > "$STUB/src/org/checkerframework/checker/units/qual/s.java" <<'EOF'
package org.checkerframework.checker.units.qual;
public @interface s {}
EOF
javac -d "$STUB/classes" "$STUB/src/org/checkerframework/checker/units/qual/s.java"

rm -rf "$CLASSES" && mkdir -p "$CLASSES"
SLICER_SRC="$TOOLS_DIR/replication_package_JSCodeSlicing/taint_slicing/src/main/scala"

echo "Compiling Nguyen taint_slicing + PipelineMain (takes ~1-2 min)..."
java -Xss8m -cp "$LIB_CP" dotty.tools.dotc.Main \
	-classpath "$LIB_CP:$STUB/classes" \
	-d "$CLASSES" \
	$(find "$SLICER_SRC" -name '*.scala') \
	"$PIPELINE_DIR/slicer_wrapper/PipelineMain.scala"

echo "$CLASSES:$LIB_CP" > "$BUILD_DIR/classpath.txt"

echo
echo "Done."
echo "  JSimplifier : $TOOLS_DIR/JSIMPLIFIER"
echo "  Slicer CP   : $BUILD_DIR/classpath.txt"
echo "  ASTGEN_BIN  : $TOOLS_DIR/$ASTGEN_NAME"
