"""Download the 3 public arXiv papers the golden set is about into docs/pdfs/.

    uv run python scripts/fetch_papers.py

They are not committed (docs/pdfs/ is in .gitignore): anyone can fetch the same files.
"""

from pathlib import Path

import httpx

PAPERS = {
    "attention-is-all-you-need.pdf": "1706.03762",  # Vaswani et al., 2017
    "bert.pdf": "1810.04805",  # Devlin et al., 2018
    "rag.pdf": "2005.11401",  # Lewis et al., 2020
}
TARGET = Path(__file__).resolve().parent.parent / "docs" / "pdfs"


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for name, arxiv_id in PAPERS.items():
            path = TARGET / name
            if path.exists():
                print(f"{name}: already there")
                continue
            response = client.get(f"https://arxiv.org/pdf/{arxiv_id}")
            response.raise_for_status()
            if not response.content.startswith(b"%PDF-"):
                raise SystemExit(f"{name}: arXiv did not return a PDF")
            path.write_bytes(response.content)
            print(f"{name}: {len(response.content) // 1024} KB")


if __name__ == "__main__":
    main()
