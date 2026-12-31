# Third-party licenses and attribution

Refbound's original code, synthetic fixtures and SVG artwork are distributed under the repository's Apache-2.0 license. The distributions include Refbound source and its development policies. Dependencies are declared in package metadata and are installed separately. Their wheels retain their own licenses and notices. The dependency lock records transitive versions and distribution hashes. The CycloneDX inventory accompanies the engineering distribution.

## Direct runtime dependencies

| Dependency | Locked version | Declared license or included notices |
| --- | --- | --- |
| NumPy | 2.5.5 | BSD-3-Clause and bundled notices |
| Hugging Face Tokenizers | 0.23.3 | Apache-2.0 |
| Griffe | 2.4.1 | ISC |
| markdown-it-py | 4.3.0 | MIT, including a separate markdown-it notice |
| Python MCP SDK | 2.3.0 | MIT, as is the separately installed MCP Types 2.3.0 |
| ONNX Runtime | 1.32.0 | MIT, with native and third-party components covered by upstream notices |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| sqlite-vec | 0.1.9 | Wheel metadata lists MIT and Apache-2.0. Preserve upstream terms and notices for the separately installed native extension. |

Transitive dependencies include AnyIO, jsonschema and Pydantic (MIT). Consult the locked wheels for complete bundled notices. Models and native dependencies are installed separately. See [Tokenizers](https://github.com/huggingface/tokenizers/blob/main/LICENSE), [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/ThirdPartyNotices.txt) and [sqlite-vec](https://github.com/asg017/sqlite-vec).

## Models and tokenizer artifacts

The [reasoning experiments](docs/v1.1-reasoning-development.md) use locally
supplied artifacts outside the product. The
[Qwen3.5-4B checkpoint](https://huggingface.co/Qwen/Qwen3.5-4B/tree/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a)
and [Unsloth GGUF conversion](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523)
declare Apache-2.0. See the [earlier local model study](docs/v1.1-semantic-development.md#larger-local-answer-selector)
for Qwen3-4B-Instruct-2507 and llama.cpp, and the
[development comparison](docs/v1.1-final-development.md) for the
DeBERTa classifier. No model, tokenizer or server binary is bundled.


- The BAAI BGE-small-en-v1.5 embedding model is provisioned from Qdrant's ONNX conversion at `aa8f8b060edb00e03bfdd08813a2949946c8ba55`. The conversion's model card declares MIT. [Pinned conversion](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/tree/aa8f8b060edb00e03bfdd08813a2949946c8ba55), [Upstream model card](https://huggingface.co/BAAI/bge-small-en-v1.5)
- The opt-in `minilm-v1` profile provisions `onnx/model.onnx`, tokenizer and configuration files directly from the [cross-encoder/ms-marco-MiniLM-L6-v2 repository](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/tree/233902d25c440f23af6f7d6e94d2946bac0bee0a/onnx) at `233902d25c440f23af6f7d6e94d2946bac0bee0a`. The repository declares Apache-2.0.
- The `generator` download uses `onnx/model_q4.onnx` and `tokenizer.json` from [HuggingFaceTB/SmolLM2-1.7B-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct/tree/31b70e2e869a7173562077fd711b654946d38674/onnx) at `31b70e2e869a7173562077fd711b654946d38674`. The [model card](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct) declares Apache-2.0.
- The cross-encoder model card upstream identifies Apache-2.0. The pinned Xenova ONNX conversion at `a09144355adeed5f58c8ed011d209bf8ee5a1fec` points upstream. Its separate license and redistribution notices for the exact converted weights and tokenizer assets remain unresolved. [Upstream model card](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2), [Pinned conversion](https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2/tree/a09144355adeed5f58c8ed011d209bf8ee5a1fec)
- `refbound provision-model embedding` explicitly downloads the pinned MIT-declared embedding artifacts from their hosting location. Refbound disables `refbound provision-model reranker` before it makes a network request. Refbound distributes no model weights, tokenizer files, or model configuration files. The upstream Apache-2.0 declaration for MiniLM remains documented. It does not confirm the terms for each converted Xenova artifact.

For the 1.3 compatibility comparison, the [conversion card](https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2/blob/a09144355adeed5f58c8ed011d209bf8ee5a1fec/README.md), upstream license and [Hub terms](https://huggingface.co/terms-of-service) supported private local testing through the public Hub. No independent license for repackaging the conversion was assumed.

If you are entitled to use the exact pinned Xenova artifacts, place them under the configured model root. For example, with `--model-root /path/to/models`, use these relative paths.

```text
reranker/onnx/model.onnx
reranker/config.json
reranker/special_tokens_map.json
reranker/tokenizer.json
reranker/tokenizer_config.json
```

Use only revision `a09144355adeed5f58c8ed011d209bf8ee5a1fec` and the expected filenames, sizes, and SHA-256 values in the [artifact manifest](src/refbound/model_artifacts.py). Run `refbound --db /path/to/index.sqlite --model-root /path/to/models doctor` to verify readiness. Hybrid retrieval and reranking run offline and reject missing or differing files. The pinned provenance links are for identification and attribution.

## Evaluation material and brand

The browser demo includes selected HTTPX Markdown and Python declarations from the pinned commits below. Its footer links to the preserved HTTPX BSD-3-Clause license. The demo uses browser-native HTML, CSS, and JavaScript without redistributed web dependencies, fonts, or media.

The reviewed external corpus is HTTPX 0.27.2 at `609df7ecc0f7cb10a1c998aa9c269bba77337c5f` and 0.28.1 at `26d48e0634e6ee9cdc0533996db289ce4b430177`. Their identical license files have SHA-256 `4ec59d544f12b5f539a3a716fd321ac58ccd8030b465221f2c880200cdf28d8d`. The [preserved BSD-3-Clause license](docs/licenses/httpx-BSD-3-Clause.txt) and original HTTPX copyright apply to the HTTPX source excerpts in the evaluation fixtures, including historical revisions. The HTTPX Code of Conduct adapts the PSF policy under CC BY-SA 3.0. The linked Wikimedia proxy diagram is CC0. Neither is distributed. The private review packet, corpus files, and indexes are outside the release. [Corpus source and linked-asset review](docs/m2-verification.md), [Python source review](docs/m4-verification.md)

The SVG logo uses original geometry. The wordmark requests Inter from the display environment and falls back to a system sans serif. Inter and JetBrains Mono are design references under the SIL Open Font License 1.1. Font files are not bundled. [Inter license](https://github.com/rsms/inter/blob/master/LICENSE.txt), [JetBrains Mono license](https://github.com/JetBrains/JetBrainsMono/blob/master/OFL.txt)

## Browser corpus

The interactive corpus carries selected unmodified source spans from the curated HTTPX and Flask releases. HTTPX excerpts retain the [Encode BSD-3-Clause notice](docs/licenses/httpx-BSD-3-Clause.txt). Flask excerpts retain the [Pallets BSD-3-Clause notice](docs/licenses/flask-BSD-3-Clause.txt). The exporter replays every citation against the exact indexed source. It does not bundle linked assets or rendered documentation builds. Other curated libraries are indexed from the operator's local Git object stores; their documentation is not shipped with the site or wheel.

## Workspace dependencies

The installed environment supplies prompt_toolkit (three-clause BSD terms), Pygments (BSD-2-Clause) and wcwidth (MIT), each with its own license. No dependency code is vendored. The registry's source licenses and exclusions remain per release. Acquired files stay in local storage. The public terminal example includes HTTPX documentation under the retained HTTPX license.
