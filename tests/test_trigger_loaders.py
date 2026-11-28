from ridgeline_quote_desk.adapters.loaders import detect_content_type
from ridgeline_quote_desk.stages import trigger
from tests.conftest import RFQS, FakeLLM, make_services


def test_detect_content_type_uses_magic_bytes(tmp_path):
    assert detect_content_type(RFQS / "rfq_02_clearwater.pdf") == "pdf"
    assert detect_content_type(RFQS / "rfq_03_tricounty.xlsx") == "xlsx"
    assert detect_content_type(RFQS / "rfq_04_handwritten.png") == "png"
    assert detect_content_type(RFQS / "rfq_01_email.txt") == "txt"
    disguised = tmp_path / "scan.txt"
    disguised.write_bytes((RFQS / "rfq_02_clearwater.pdf").read_bytes())
    assert detect_content_type(disguised) == "pdf"


def test_trigger_loads_text_pdf_xlsx(services):
    raws = {r.rfq_id: r for r in trigger.run(services, ["rfq_01_email", "rfq_02_clearwater", "rfq_03_tricounty"])}
    assert set(raws) == {"rfq_01_email", "rfq_02_clearwater", "rfq_03_tricounty"}
    assert "6204-2RS" in raws["rfq_01_email"].text
    assert "APX-HF-JIC08-90" in raws["rfq_02_clearwater"].text and raws["rfq_02_clearwater"].content_type == "pdf"
    xlsx = raws["rfq_03_tricounty"]
    assert "NF-999120" in xlsx.text and "Deliver to Plant 2" in xlsx.text
    assert "Row 7:  | same as above but 1/2\"" in xlsx.text


def test_image_is_transcribed_by_vision_model(settings):
    llm = FakeLLM(vision=lambda **_: {"text": "6205 2RS brgs x 30", "legibility_issues": []})
    svc = make_services(settings, llm)
    raw = trigger.run(svc, ["rfq_04_handwritten"])[0]
    assert raw.content_type == "png" and raw.text == "6205 2RS brgs x 30"
    assert llm.calls[0]["images"][0].name == "rfq_04_handwritten.png"
    assert llm.calls[0]["model"] == settings.model_for("vision")


def test_unreadable_file_yields_empty_text_with_reason(settings):
    def boom(**_):
        raise RuntimeError("vision down")

    svc = make_services(settings, FakeLLM(vision=boom))
    raw = trigger.run(svc, ["rfq_04_handwritten"])[0]
    assert raw.text == "" and "vision down" in raw.metadata["load_error"]
