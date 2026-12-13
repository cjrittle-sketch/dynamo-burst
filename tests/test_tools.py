import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPLIT = REPO_ROOT / "tools" / "split.py"
COLLECT = REPO_ROOT / "tools" / "collect.py"


class SplitTests(unittest.TestCase):
    def write_job(self, jobs_dir, filename, job):
        path = jobs_dir / filename
        path.write_text(json.dumps(job), encoding="utf-8")
        return path

    def run_split(self, jobs_dir, shards, out_dir, clean_shards=False):
        command = [
            sys.executable,
            str(SPLIT),
            "--jobs-dir",
            str(jobs_dir),
            "--shards",
            str(shards),
            "--out-dir",
            str(out_dir),
        ]
        if clean_shards:
            command.append("--clean-shards")
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_sensitive_job_aborts_split(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "a-public.json",
                {"job_id": "public-1", "prompt_text": "Public prompt"},
            )
            self.write_job(
                jobs_dir,
                "b-sensitive.json",
                {
                    "job_id": "sensitive-1",
                    "prompt_text": "Private prompt",
                    "sensitive": True,
                },
            )
            out_dir = root / "shards"

            result = self.run_split(jobs_dir, 2, out_dir)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("REFUSED", result.stderr)
            self.assertFalse(out_dir.exists())

    def test_jobs_are_distributed_round_robin(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            for index in range(5):
                self.write_job(
                    jobs_dir,
                    f"job-{index}.json",
                    {"job_id": f"job-{index}", "prompt_text": "Prompt"},
                )
            out_dir = root / "shards"

            result = self.run_split(jobs_dir, 3, out_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                sorted(path.name for path in out_dir.iterdir()),
                ["shard-0000.json", "shard-0001.json", "shard-0002.json"],
            )
            shard_ids = [
                [job["job_id"] for job in json.loads(
                    (out_dir / f"shard-{index:04d}.json").read_text(
                        encoding="utf-8"
                    )
                )]
                for index in range(3)
            ]
            self.assertEqual(
                shard_ids,
                [["job-0", "job-3"], ["job-1", "job-4"], ["job-2"]],
            )

    def test_existing_shard_files_survive_rerun_by_default(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "job.json",
                {"job_id": "job-1", "prompt_text": "Prompt"},
            )
            out_dir = root / "shards"
            out_dir.mkdir()
            stale_shard = out_dir / "shard-9999.json"
            stale_shard.write_text("stale", encoding="utf-8")

            result = self.run_split(jobs_dir, 1, out_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(stale_shard.read_text(encoding="utf-8"), "stale")

    def test_clean_shards_removes_stale_shards_and_preserves_other_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "job.json",
                {"job_id": "job-1", "prompt_text": "Prompt"},
            )
            out_dir = root / "shards"
            out_dir.mkdir()
            (out_dir / "shard-9999.json").write_text(
                "stale", encoding="utf-8"
            )
            unrelated = out_dir / "notes.json"
            unrelated.write_text("keep", encoding="utf-8")

            result = self.run_split(jobs_dir, 1, out_dir, clean_shards=True)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((out_dir / "shard-9999.json").exists())
            self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")

    def test_prompt_file_is_inlined(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            prompt_file = root / "prompt.txt"
            prompt_file.write_text("Prompt from file\n", encoding="utf-8")
            self.write_job(
                jobs_dir,
                "job.json",
                {"job_id": "file-prompt", "prompt_file": str(prompt_file)},
            )
            out_dir = root / "shards"

            result = self.run_split(jobs_dir, 1, out_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            shard = json.loads(
                (out_dir / "shard-0000.json").read_text(encoding="utf-8")
            )
            self.assertEqual(shard[0]["prompt_text"], "Prompt from file\n")
            self.assertNotIn("prompt_file", shard[0])

    def test_invalid_job_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "job.json",
                {"job_id": "bad/id", "prompt_text": "Prompt"},
            )

            result = self.run_split(jobs_dir, 1, root / "shards")

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("bad job_id", result.stderr)

    def test_non_object_job_json_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()

            for content in (["not", "an", "object"], "not an object"):
                with self.subTest(content=content):
                    self.write_job(jobs_dir, "job.json", content)

                    result = self.run_split(jobs_dir, 1, root / "shards")

                    self.assertEqual(result.returncode, 2)
                    self.assertIn("job must be a JSON object", result.stderr)

    def test_missing_job_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "job.json",
                {"prompt_text": "Prompt"},
            )

            result = self.run_split(jobs_dir, 1, root / "shards")

            self.assertEqual(result.returncode, 2)
            self.assertIn("bad job_id None", result.stderr)

    def test_empty_jobs_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()

            result = self.run_split(jobs_dir, 1, root / "shards")

            self.assertEqual(result.returncode, 2)
            self.assertIn("no job JSON files", result.stderr)


class CollectTests(unittest.TestCase):
    def write_expected_jobs(self, shards_dir, job_ids):
        shards_dir.mkdir()
        (shards_dir / "shard-0000.json").write_text(
            json.dumps(
                [
                    {"job_id": job_id, "prompt_text": "Prompt"}
                    for job_id in job_ids
                ]
            ),
            encoding="utf-8",
        )

    def write_result(self, results_dir, subdir, job_id):
        result_dir = results_dir / subdir
        result_dir.mkdir(parents=True, exist_ok=True)
        (result_dir / f"{job_id}.json").write_text(
            json.dumps({"job_id": job_id, "ok": True, "response": "Done"}),
            encoding="utf-8",
        )

    def run_collect(self, results_dir, shards_dir, out_dir, dry_run=False):
        command = [
            sys.executable,
            str(COLLECT),
            "--results-dir",
            str(results_dir),
            "--shards-dir",
            str(shards_dir),
            "--out",
            str(out_dir),
        ]
        if dry_run:
            command.append("--dry-run")
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_all_ok_results_write_correct_manifest_and_jsonl(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1", "job-2", "job-3"])
            results_dir = root / "results"
            results_dir.mkdir()
            for job_id in ("job-1", "job-2", "job-3"):
                self.write_result(results_dir, f"shard-{job_id}", job_id)
            out_dir = root / "merged"

            result = self.run_collect(results_dir, shards_dir, out_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads(
                (out_dir / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["total_jobs"], 3)
            self.assertEqual(manifest["ok"], 3)
            self.assertEqual(manifest["failed"], 0)
            self.assertEqual(manifest["missing"], [])
            result_records = [
                json.loads(line)
                for line in (out_dir / "results.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(len(result_records), 3)
            self.assertEqual(
                {record["job_id"] for record in result_records},
                {"job-1", "job-2", "job-3"},
            )

    def test_dry_run_prints_manifest_without_writing_outputs(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(
                shards_dir, ["job-ok", "job-failed", "job-missing"]
            )
            results_dir = root / "results"
            results_dir.mkdir()
            self.write_result(results_dir, "shard-0", "job-ok")
            failed_dir = results_dir / "shard-0"
            (failed_dir / "job-failed.json").write_text(
                json.dumps(
                    {"job_id": "job-failed", "ok": False, "error": "failed"}
                ),
                encoding="utf-8",
            )
            out_dir = root / "merged"

            result = self.run_collect(
                results_dir, shards_dir, out_dir, dry_run=True
            )

            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, "")
            manifest = json.loads(result.stdout)
            self.assertEqual(manifest["total_jobs"], 3)
            self.assertEqual(manifest["ok"], 1)
            self.assertEqual(manifest["failed"], 1)
            self.assertEqual(manifest["missing"], ["job-missing"])
            self.assertEqual(
                manifest["failed_jobs"],
                [{"job_id": "job-failed", "error": "failed"}],
            )
            self.assertFalse(out_dir.exists())

    def test_missing_result_is_reported_and_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1", "job-2"])
            results_dir = root / "results"
            results_dir.mkdir()
            self.write_result(results_dir, "shard-0", "job-1")
            out_dir = root / "merged"

            result = self.run_collect(results_dir, shards_dir, out_dir)

            self.assertNotEqual(result.returncode, 0)
            manifest = json.loads(
                (out_dir / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["missing"], ["job-2"])

    def test_unknown_result_job_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1"])
            results_dir = root / "results"
            results_dir.mkdir()
            self.write_result(results_dir, "shard-0", "job-1")
            self.write_result(results_dir, "shard-0", "unknown-job")
            out_dir = root / "merged"

            result = self.run_collect(results_dir, shards_dir, out_dir)

            self.assertEqual(result.returncode, 2)
            self.assertIn("unknown result job_id 'unknown-job'", result.stderr)
            self.assertFalse(out_dir.exists())

    def test_malformed_result_json_crashes_before_writing_output(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1"])
            results_dir = root / "results"
            result_dir = results_dir / "shard-0"
            result_dir.mkdir(parents=True)
            (result_dir / "job-1.json").write_text("{", encoding="utf-8")
            out_dir = root / "merged"

            result = self.run_collect(results_dir, shards_dir, out_dir)

            self.assertEqual(result.returncode, 1)
            self.assertIn("JSONDecodeError", result.stderr)
            self.assertFalse(out_dir.exists())

    def test_missing_shards_directory_exits_with_error(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            results_dir = root / "results"
            results_dir.mkdir()
            shards_dir = root / "missing-shards"
            out_dir = root / "merged"

            result = self.run_collect(results_dir, shards_dir, out_dir)

            self.assertEqual(result.returncode, 2)
            self.assertIn("--shards-dir not a directory", result.stderr)
            self.assertFalse(out_dir.exists())


if __name__ == "__main__":
    unittest.main()
