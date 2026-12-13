import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPLIT = REPO_ROOT / "tools" / "split.py"
COLLECT = REPO_ROOT / "tools" / "collect.py"
WORKER = REPO_ROOT / "worker" / "worker.py"


class SplitTests(unittest.TestCase):
    def write_job(self, jobs_dir, filename, job):
        path = jobs_dir / filename
        path.write_text(json.dumps(job), encoding="utf-8")
        return path

    def run_split(self, jobs_dir, shards, out_dir):
        return subprocess.run(
            [
                sys.executable,
                str(SPLIT),
                "--jobs-dir",
                str(jobs_dir),
                "--shards",
                str(shards),
                "--out-dir",
                str(out_dir),
            ],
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

    def test_rerun_removes_stale_shards_but_preserves_other_files(self):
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
            (out_dir / "shard-0001.json").write_text("[]", encoding="utf-8")
            (out_dir / "notes.json").write_text("{}", encoding="utf-8")

            result = self.run_split(jobs_dir, 1, out_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                sorted(path.name for path in out_dir.iterdir()),
                ["notes.json", "shard-0000.json"],
            )

    def test_shard_named_directory_reports_cleanup_error(self):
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
            (out_dir / "shard-0000.json").mkdir()

            result = self.run_split(jobs_dir, 1, out_dir)

            self.assertEqual(result.returncode, 2)
            self.assertIn("cannot replace shard output directory", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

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

    def test_non_string_prompt_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            self.write_job(
                jobs_dir,
                "job.json",
                {"job_id": "job-1", "prompt_text": ["not", "text"]},
            )

            result = self.run_split(jobs_dir, 1, root / "shards")

            self.assertEqual(result.returncode, 2)
            self.assertIn("prompt_text must be a string", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_malformed_job_json_reports_error_without_traceback(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            jobs_dir = root / "jobs"
            jobs_dir.mkdir()
            (jobs_dir / "broken.json").write_text("{", encoding="utf-8")

            result = self.run_split(jobs_dir, 1, root / "shards")

            self.assertEqual(result.returncode, 2)
            self.assertIn("could not read job JSON", result.stderr)
            self.assertNotIn("Traceback", result.stderr)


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

    def run_collect(self, results_dir, shards_dir, out_dir):
        return subprocess.run(
            [
                sys.executable,
                str(COLLECT),
                "--results-dir",
                str(results_dir),
                "--shards-dir",
                str(shards_dir),
                "--out",
                str(out_dir),
            ],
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

    def test_duplicate_expected_job_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            shards_dir.mkdir()
            jobs = [{"job_id": "job-1"}, {"job_id": "job-1"}]
            (shards_dir / "shard-0000.json").write_text(
                json.dumps(jobs), encoding="utf-8"
            )
            results_dir = root / "results"
            results_dir.mkdir()

            result = self.run_collect(results_dir, shards_dir, root / "merged")

            self.assertEqual(result.returncode, 2)
            self.assertIn("duplicate expected job_id", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

    def test_unrelated_json_files_in_shards_dir_are_ignored(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1"])
            (shards_dir / "notes.json").write_text("{}", encoding="utf-8")
            results_dir = root / "results"
            self.write_result(results_dir, "shard-a", "job-1")

            result = self.run_collect(results_dir, shards_dir, root / "merged")

            self.assertEqual(result.returncode, 0, result.stderr)

    def test_duplicate_results_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shards_dir = root / "shards"
            self.write_expected_jobs(shards_dir, ["job-1"])
            results_dir = root / "results"
            self.write_result(results_dir, "shard-a", "job-1")
            self.write_result(results_dir, "shard-b", "job-1")

            result = self.run_collect(results_dir, shards_dir, root / "merged")

            self.assertEqual(result.returncode, 2)
            self.assertIn("duplicate result for job_id", result.stderr)
            self.assertNotIn("Traceback", result.stderr)


class WorkerTests(unittest.TestCase):
    def run_worker(self, shard, out_dir):
        return subprocess.run(
            [
                sys.executable,
                str(WORKER),
                "--shard",
                str(shard),
                "--out",
                str(out_dir),
                "--model",
                "unused",
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_invalid_job_id_cannot_write_outside_output_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shard = root / "shard.json"
            shard.write_text(
                json.dumps(
                    [{"job_id": "../escaped", "prompt_text": "Prompt"}]
                ),
                encoding="utf-8",
            )
            out_dir = root / "results"

            result = self.run_worker(shard, out_dir)

            self.assertEqual(result.returncode, 1)
            self.assertFalse((root / "escaped.json").exists())
            self.assertEqual(list(out_dir.iterdir()), [])
            self.assertIn("invalid job_id", result.stderr)

    def test_invalid_prompt_writes_failure_record_without_request(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shard = root / "shard.json"
            shard.write_text(
                json.dumps([{"job_id": "job-1", "prompt_text": None}]),
                encoding="utf-8",
            )
            out_dir = root / "results"

            result = self.run_worker(shard, out_dir)

            self.assertEqual(result.returncode, 1)
            record = json.loads(
                (out_dir / "job-1.json").read_text(encoding="utf-8")
            )
            self.assertFalse(record["ok"])
            self.assertIn("prompt_text must be a string", record["error"])
            self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
