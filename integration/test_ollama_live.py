"""Optional local test. Requires a running Ollama server and an installed model."""
import os
import unittest

from src.agent.explainer import get_llm


@unittest.skipUnless(os.getenv("RUN_OLLAMA_LIVE") == "1", "Explicit opt-in required")
class OllamaLiveTest(unittest.TestCase):
    def test_local_generation(self):
        model = get_llm()
        self.assertIn(model.base_url, ("http://localhost:11434", "http://127.0.0.1:11434",
                                      "http://host.docker.internal:11434"))
        answer = model.invoke("Réponds seulement OK.", options={"num_predict": 12})
        self.assertTrue(answer.text.strip())
