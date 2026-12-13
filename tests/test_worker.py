import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from worker import worker


class WorkerTests(unittest.TestCase):
    def test_one_job_writes_documented_result(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            shard_path = root / "shard.json"
            out_dir = root / "results"
            shard_path.write_text(
                json.dumps(
                    [
                        {
                            "job_id": "smoke-001",
                            "prompt_text": "Say hello.",
                            "max_output_tokens": 12,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            response = mock.MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = json.dumps(
                {
                    "response": "Hello!",
                    "prompt_eval_count": 7,
                    "eval_count": 3,
                }
            ).encode("utf-8")

            with (
                mock.patch.object(
                    sys,
                    "argv",
                    [
                        "worker.py",
                        "--shard",
                        str(shard_path),
                        "--out",
                        str(out_dir),
                        "--model",
                        "test-model",
                    ],
                ),
                mock.patch.object(
                    worker.urllib.request,
                    "urlopen",
                    return_value=response,
                ) as urlopen,
            ):
                self.assertEqual(worker.main(), 0)

            urlopen.assert_called_once()
            request = urlopen.call_args.args[0]
            self.assertEqual(
                json.loads(request.data),
                {
                    "model": "test-model",
                    "prompt": "Say hello.",
                    "stream": False,
                    "options": {"num_predict": 12},
                },
            )
            self.assertEqual(
                request.full_url,
                f"{worker.OLLAMA_URL.rstrip('/')}/api/generate",
            )

            result_files = list(out_dir.iterdir())
            self.assertEqual(
                [path.name for path in result_files],
                ["smoke-001.json"],
            )
            result = json.loads(result_files[0].read_text(encoding="utf-8"))
            self.assertEqual(
                set(result),
                {
                    "job_id",
                    "ok",
                    "output",
                    "prompt_eval_count",
                    "eval_count",
                    "duration_ms",
                },
            )
            self.assertEqual(result["job_id"], "smoke-001")
            self.assertTrue(result["ok"])
            self.assertEqual(result["output"], "Hello!")
            self.assertEqual(result["prompt_eval_count"], 7)
            self.assertEqual(result["eval_count"], 3)
            self.assertIsInstance(result["duration_ms"], int)
            self.assertGreaterEqual(result["duration_ms"], 0)


if __name__ == "__main__":
    unittest.main()
