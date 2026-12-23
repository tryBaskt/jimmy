import base64
import json

import boto3
import httpx
import pytest
from made_up import ABOUT, OCTOBER, SEPTEMBER

from api import pdf
from api.portfolios import worker
from api.portfolios.traits import TRAITS
from api.prompts import store
from api.research_papers.quotes import MAX_QUOTES


@pytest.fixture
def model(llm):
    """Stands in for the user's model, and does each step. `statements` is what it reads in each file, by the file's text.
    Change the rest to change its other answers. `asked` is what it was asked, step by step."""

    class Model:
        def __init__(self):
            self.statements = {"2026-09": SEPTEMBER, "2026-10": OCTOBER}
            self.second_reading = None
            self.is_monthly_report = True
            self.search, self.another_search = "Why did gold rise?", ""
            self.reasons = [
                {"kind": "NEWS", "reason": "Gold rose.", "evidence_ids": ["S"], "confidence": "MEDIUM"},
                {"kind": "NEWS", "reason": "Made up.", "evidence_ids": ["S999"], "confidence": "HIGH"},
            ]
            self.traits = {}
            self.asked = []

        def steps(self):
            return [step for step, _ in self.asked]

        def __call__(self, body):
            instructions, content = body["system"], body["messages"][0]["content"]
            text = content if isinstance(content, str) else content[1]["text"]
            read = store.load("read_monthly_statement").text
            traits = "\n".join(f"- {name}: {meaning}" for name, meaning in TRAITS.items())
            step = {
                read: "read",
                store.load("reread_monthly_statement").fill(read_monthly_statement=read): "read again",
                store.load("describe_new_holdings").text: "describe",
                store.load("explain_portfolio_decision").text: "explain",
                store.load("write_portfolio_profile").fill(traits=traits): "write",
                store.load("score_paper_to_portfolio").fill(max_quotes=MAX_QUOTES): "interest",
            }.get(instructions, "group")
            parts = [part.split("\n") for part in text.split("\n\n")]
            data = {part[0][1:-1]: json.loads(part[1]) for part in parts if len(part) == 3}
            self.asked.append((step, data))
            return getattr(self, step.replace(" ", "_"))(data, content)

        def read(self, _, content):
            file = base64.b64decode(content[0]["source"]["data"])
            accounts = self.statements[pdf.read_pages(file)[0].split()[0]]
            return {"is_monthly_report": self.is_monthly_report, "accounts": accounts}

        def read_again(self, _, content):
            return {"is_monthly_report": True, "accounts": self.second_reading}

        def describe(self, data, _):
            return {"securities": [{"symbol": s["symbol"], **ABOUT} for s in data["securities"]]}

        def group(self, data, _):
            ids = [change["id"] for change in data["changes"]]
            decision = {"title": "Moved into gold", "what_changed": "", "change_ids": ids, "search": self.search}
            return {"decisions": [decision]}

        def explain(self, data, _):
            news = [article["id"] for article in data["news"]]
            reasons = [
                {**reason, "evidence_ids": news[:1] if reason["evidence_ids"] == ["S"] else reason["evidence_ids"]}
                for reason in self.reasons
            ]
            return {"reasons": reasons, "summary": "This looks like...", "another_search": self.another_search}

        def write(self, data, _):
            good = {
                "status": "SHOWN",
                "finding": "Half is in oil.",
                "evidence_ids": [data["holdings"][0]["id"], "P999"],
                "confidence": "HIGH",
                "change": "More gold.",
            }
            traits = [{"trait": name, **good, **self.traits.get(name, {})} for name in TRAITS]
            return {"summary": "You like oil.", "traits": traits}

    llm.answer = Model()
    return llm.answer


@pytest.fixture
def bigdata(monkeypatch):
    """Stands in for Bigdata.com's search. `searches` is what it was sent."""

    class Bigdata:
        status, error = 200, ""

        def post(self, url, headers, json, timeout):
            assert url == "https://api.bigdata.com/v1/search"
            self.searches.append(json)
            if self.status != 200:
                return httpx.Response(self.status, json={"errors": [{"message": self.error}]})
            article = {
                "headline": f"Gold climbs {len(self.searches)}",
                "timestamp": "2026-10-07T09:00:00Z",
                "source": {"name": "A newspaper"},
                "url": "https://news.test/gold",
                "chunks": [{"cnum": 1, "text": "Gold rose."}],
            }
            return httpx.Response(200, json={"results": [article]})

    fake = Bigdata()
    fake.searches = []
    monkeypatch.setattr("jimmy_common.plugins.bigdata.httpx.post", fake.post)
    return fake


@pytest.fixture
def with_news(ana, bigdata):
    ana.put("/plugins/bigdata/key", json={"api_key": "made-up-bigdata-key-0000"})
    return bigdata


@pytest.fixture
def portfolio(ana):
    return ana.post("/portfolios", json={"name": "Long-term"}).json()["id"]


@pytest.fixture
def add_upload(ana, portfolio, make_pdf):
    """Uploads statements together, the way the web app does. Returns why any were refused, by file name. Give a file to
    use it instead of a made-up statement for that month."""

    def add(*months, **files):
        uploaded = []
        for name in [*months, *files]:
            file_id = ana.post(f"/portfolios/{portfolio}/reports/upload-link").json()["upload_id"]
            file = files.get(name) or make_pdf(f"{name} statement\n{name[:7]}-01 to {name[:7]}-28")
            boto3.client("s3").put_object(Bucket="reports", Key=f"temporary/ana/{file_id}.pdf", Body=file)
            uploaded.append({"file_id": file_id, "file_name": f"{name}.pdf"})
        answer = ana.post(f"/portfolios/{portfolio}/uploads", json={"files": uploaded})
        assert answer.status_code == 200
        return {refusal["file_name"]: refusal["reason"] for refusal in answer.json()["refused"]}

    return add


@pytest.fixture
def details(ana, portfolio):
    return lambda: ana.get(f"/portfolios/{portfolio}").json()


@pytest.fixture
def run_reports(run_queue):
    return lambda only=None: run_queue(worker.handler, "PORTFOLIO_REPORTS", only)
