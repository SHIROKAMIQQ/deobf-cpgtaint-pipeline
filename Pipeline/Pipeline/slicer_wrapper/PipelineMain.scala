// ============================================================
// PipelineMain.scala
//
// Thin driver around Nguyen et al.'s taint slicer
// (replication_package_JSCodeSlicing/taint_slicing).
//
// It calls the slicer's own class, CodeSlice.JoernDataFlowAnalysis,
// with no changes to the slicing algorithm, sources, sinks, semantics
// or Joern version. It only replaces the I/O around it, because the
// original Main.scala:
//
//   1. Hardcodes ./src/main/resources/input and output, and keeps a
//      checkpoint.txt that silently skips packages it has "seen"
//      (so a second condition with the same package names is skipped).
//   2. Names slice files <package>_<currentTimeMillis>.txt, so two slices
//      written in the same millisecond overwrite each other.
//   3. Only reports success/failure on stdout, so CPG-generation failures
//      cannot be told apart from analysis failures or timeouts.
//
// Usage:
//   PipelineMain <inputDir> <outputDir> [timeoutSeconds=180]
//
// Writes to <outputDir>:
//   status.json          phase reached, timings, CPG stats, slice count
//   slice_0000.txt ...   one file per entry of analyzer.slicedPaths
//   cpg.bin              written by Joern (same as the original Main)
// ============================================================

import CodeSlice.JoernDataFlowAnalysis
import io.shiftleft.semanticcpg.language.*

import java.io.{File, PrintWriter}
import java.nio.charset.StandardCharsets
import java.nio.file.{Files, Paths, StandardCopyOption}
import java.util.concurrent.TimeoutException
import scala.collection.mutable
import scala.concurrent.*
import scala.concurrent.ExecutionContext.Implicits.global
import scala.concurrent.duration.*

object PipelineMain {

	// Same value as TIMEOUT_SECONDS in the original Main.scala.
	private val DEFAULT_TIMEOUT_SECONDS = 180

	private val status = mutable.LinkedHashMap[String, Any]()
	private var statusPath: String = ""

	// --------------------------------------------------------
	// Minimal JSON writer (avoids extra dependencies)
	// --------------------------------------------------------

	private def jsonString(s: String): String = {
		val sb = new StringBuilder("\"")
		s.foreach {
			case '"'  => sb.append("\\\"")
			case '\\' => sb.append("\\\\")
			case '\n' => sb.append("\\n")
			case '\r' => sb.append("\\r")
			case '\t' => sb.append("\\t")
			case c if c < ' ' => sb.append(f"\\u${c.toInt}%04x")
			case c => sb.append(c)
		}
		sb.append("\"").toString
	}

	private def jsonValue(v: Any): String = v match {
		case null => "null"
		case s: String => jsonString(s)
		case b: Boolean => b.toString
		case n: Int => n.toString
		case n: Long => n.toString
		case d: Double => f"$d%.3f"
		case xs: Seq[?] => xs.map(jsonValue).mkString("[", ", ", "]")
		case other => jsonString(other.toString)
	}

	// Written atomically after every phase, so if the process is killed
	// externally the last phase reached is still on disk.
	private def writeStatus(): Unit = synchronized {
		val body = status.map { case (k, v) => s"  ${jsonString(k)}: ${jsonValue(v)}" }
			.mkString("{\n", ",\n", "\n}\n")
		val tmp = Paths.get(statusPath + ".tmp")
		Files.write(tmp, body.getBytes(StandardCharsets.UTF_8))
		Files.move(tmp, Paths.get(statusPath), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
	}

	private def setStatus(pairs: (String, Any)*): Unit = synchronized {
		pairs.foreach { case (k, v) => status(k) = v }
		writeStatus()
	}

	private def seconds(t0: Long): Double = (System.nanoTime() - t0) / 1e9

	// --------------------------------------------------------
	// Main
	// --------------------------------------------------------

	def main(args: Array[String]): Unit = {

		if (args.length < 2) {
			System.err.println("Usage: PipelineMain <inputDir> <outputDir> [timeoutSeconds]")
			System.exit(2)
		}

		val inputDir = new File(args(0)).getAbsolutePath
		val outputDir = new File(args(1)).getAbsolutePath
		val timeoutSeconds = if (args.length >= 3) args(2).toInt else DEFAULT_TIMEOUT_SECONDS

		new File(outputDir).mkdirs()
		statusPath = s"$outputDir/status.json"

		setStatus(
			"input_dir" -> inputDir,
			"timeout_seconds" -> timeoutSeconds,
			"phase" -> "started",
			"timed_out" -> false,
			"error" -> null
		)

		val tStart = System.nanoTime()

		val work = Future {

			// Same constructor call as the original Main.scala.
			val analyzer = new JoernDataFlowAnalysis(
				inputDir = inputDir,
				outputDir = outputDir
			)

			// --- Phase 1: CPG generation -------------------------
			// `cpg` is a lazy val in JoernDataFlowAnalysis; touching it here
			// runs exactly what runDataFlowAnalysis() would trigger on first
			// access (jssrc2cpg + default overlays + OssDataFlow), but lets
			// us time it and detect failure separately.
			setStatus("phase" -> "cpg_generating")
			val tCpg = System.nanoTime()
			val cpg = analyzer.cpg

			// jssrc2cpg skips files astgen cannot parse (and files matching
			// its default ignore regex) without failing, so record how many
			// source files actually made it into the CPG.
			val cpgFiles = cpg.file.name.l
				.filterNot(n => n == "<unknown>" || n == "<includes>" || n.isEmpty)
				.distinct
				.sorted

			setStatus(
				"phase" -> "cpg_done",
				"cpg_seconds" -> seconds(tCpg),
				"cpg_file_count" -> cpgFiles.size,
				"cpg_files" -> cpgFiles,
				"cpg_method_count" -> cpg.method.size,
				"cpg_call_count" -> cpg.call.size
			)

			// --- Phase 2: taint-based slicing ---------------------
			setStatus("phase" -> "slicing")
			val tSlice = System.nanoTime()
			analyzer.runDataFlowAnalysis()

			val slices = analyzer.slicedPaths.toList
			setStatus("phase" -> "slicing_done", "slicing_seconds" -> seconds(tSlice))

			// --- Phase 3: write slices (collision-free names) -----
			slices.zipWithIndex.foreach { case (slice, i) =>
				val pw = new PrintWriter(new File(f"$outputDir/slice_$i%04d.txt"), "UTF-8")
				try pw.write(slice) finally pw.close()
			}

			setStatus(
				"slice_count" -> slices.size,
				"nonempty_slice_count" -> slices.count(_.trim.nonEmpty)
			)

			analyzer.close()
		}

		var exitCode = 0

		try {
			Await.result(work, timeoutSeconds.seconds)
			setStatus("phase" -> "done", "total_seconds" -> seconds(tStart))
		} catch {
			case _: TimeoutException =>
				// Same semantics as the original Main: the package is abandoned
				// after TIMEOUT_SECONDS. "phase" keeps the last phase reached.
				setStatus("timed_out" -> true, "total_seconds" -> seconds(tStart))
				exitCode = 3
			case e: Throwable =>
				setStatus(
					"error" -> s"${e.getClass.getName}: ${e.getMessage}",
					"total_seconds" -> seconds(tStart)
				)
				e.printStackTrace()
				exitCode = 1
		}

		// Hard exit: a timed-out Future keeps running on a pool thread
		// otherwise, which is also why each package gets its own JVM.
		System.exit(exitCode)
	}
}
