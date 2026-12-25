# Check Python calls before a dependency upgrade

`refbound check-calls` asks whether the arguments written in a Python file still fit the declared signature at two exact indexed versions. It uses Refbound's static API inventories and verifies declaration citations against the stored source bytes. The command is useful in a dependency upgrade pull request, after both inventories have been prepared.

```sh
refbound --db index.sqlite3 check-calls httpx 0.27.2 0.28.1 \
  --import-package httpx \
  --from-commit 609df7ecc0f7cb10a1c998aa9c269bba77337c5f \
  --to-commit 26d48e0634e6ee9cdc0533996db289ce4b430177 \
  caller.py > call-review.json
```

For example, `import httpx as h` followed by `h.Client(proxies=proxy_settings)` binds to the older signature. The removed keyword fails to bind at the newer endpoint. The JSON identifies the call's line and byte column, then supplies independently verifiable citations for each declaration. The [HTTPX release notes](https://github.com/encode/httpx/releases/tag/0.28.0) document this removal. To reconstruct the index, ingest each pinned commit of `encode/httpx` separately and run `build-api httpx --version VERSION --repo /path/to/httpx --import-package httpx` for each. These actions use Git objects and a static analyzer.

| Exit | Meaning |
| --- | --- |
| 0 | At least one covered call was found and all covered call shapes bind to both declarations. |
| 3 | At least one covered call binds at the older version and is rejected or its declaration is absent at the newer version. |
| 4 | No conclusive passing or breaking result. Inspect individual findings for uncertainty or an invalid baseline call. |
| 1 or 2 | Operational or input failure. |

Reports include the supplied source digest, the two scope commits and the positional count and keyword names for each call. Complete argument expressions stay out of the output. Declaration evidence contains verbatim indexed source, so review a report before sharing it. Pass `-` for UTF-8 input on stdin. Check a file up to 128 KiB and up to 64 distinct direct symbols per invocation. Larger files or citation sets require a smaller unit of review.

The scanner recognizes direct calls through explicit top-level imports, including aliases and statically resolved re-exports. It checks supported functions, class constructors, explicit class-qualified methods, class methods and static methods. For example, `Client.send(client, data)` supplies the receiver explicitly, whereas `Client.from_url(url)` implicitly supplies the class if `from_url` is a class method. Immediate calls such as `Client().send(data)` and `Handler()(event)` are supported for statically simple classes with no custom constructor or bases. Re-run `build-api` on an older index to add declared `__call__` methods without replacing its existing citations.

The scanner reports uncertainty for detectable rebinding, starred arguments, ambiguous imports, unknown decorators, uncertain inline construction and unresolved declarations. Calls through arbitrary computed receivers or inferred object variables are outside the visible call set. A runtime monkeypatch or dynamic export can alter behavior. Matching call shapes do not establish type, value, runtime behavior or migration correctness. Review coverage, especially when the file contains very few visible calls. Only the requested versions and repository are eligible for a two-version conclusion.

MCP clients can call `check_calls` with `package`, `from_version`, `to_version`, `import_package` and inline UTF-8 `source` up to 64 KiB. Optional `from_commit` and `to_commit` bind the expected Git identities. The tool uses the server's local read-only index. It grants no file path or command execution capability and returns the same structured verdict without a process exit code.

For CI, preserve `call-review.json` on exits 3 and 4 and review the source before changing a call. Pin the expected Git commits in the gate configuration. Treat the reports as data when forwarding them to an assistant.
