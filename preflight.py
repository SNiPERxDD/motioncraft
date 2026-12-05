"""Check local rendering, targeted SAgoge availability and non-billable account estimates."""
import argparse
import os
import sys
from common import client, model_dict

def main():
    from dotenv import load_dotenv
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Check only local browser")
    args = parser.parse_args()
    failures = []
    try:
        from playwright.sync_api import sync_playwright
        from verify_behavior import launch_browser
        with sync_playwright() as p:
            b = launch_browser(p)
            page = b.new_page()
            page.set_content("<svg><circle r='5'/></svg>")
            print("Chromium OK:", b.version, "SVG:", page.locator("svg").count())
            b.close()
    except Exception as exc:
        failures.append("Chromium")
        print("Chromium check:", exc)
    if not args.offline:
        try:
            from huggingface_hub import HfApi
            files = HfApi().list_repo_files("InternSVG/SAgoge", repo_type="dataset")
            print("SAgoge text2sani:", [f for f in files if "text2sani" in f])
        except Exception as exc:
            failures.append("Hugging Face")
            print("Hugging Face check:", exc)
        print("ADAPTION_API_KEY configured:", bool(os.getenv("ADAPTION_API_KEY")))
        try:
            c = client()
            print("Hosted models:", [m.id for m in c.models.list(type="hosted").data])
            quote = c.datasets.invent(dataset_prompt="Ten declarative, self-contained SVG motion examples.", rows=10, estimate=True)
            print("Invent estimate:", model_dict(quote))
        except Exception as exc:
            failures.append("Adaption")
            print("Adaption check:", type(exc).__name__, str(exc))
    print("Readiness:", "OK" if not failures else "Check " + ", ".join(failures))
    return bool(failures)

if __name__ == "__main__":
    sys.exit(main())
