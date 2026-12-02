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
#   tools/astgen-linux                   astgen v3.35.0 (same as slicer Dockerfile)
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
		sed -i 's#https://registry.npmmirror.com#https://registry.npmjs.org#g' package-lock.json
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

if [ ! -x astgen-linux ]; then
	curl -fL -o astgen-linux \
		"https://github.com/joernio/astgen/releases/download/$ASTGEN_VERSION/astgen-linux"
	chmod +x astgen-linux
fi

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
echo "  ASTGEN_BIN  : $TOOLS_DIR/astgen-linux"
