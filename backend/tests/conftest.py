import os
import tempfile

# Never touch the real database or the network from tests.
os.environ["AUTO_SYNC"] = "0"
os.environ["GEMINI_API_KEY"] = os.environ["GEMMA_API_KEY"] = ""
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db").replace("\\", "/"))
