# CodeMode

CodeMode runs a JavaScript tool body in a separate QuickJS-NG worker. The Blood host owns the model session, tool set and credentials. The worker is launched on demand from `vamp-js` next to the resolved `vamp` binary. It receives a minimal environment, a 256 MiB engine memory limit and a 512 KiB engine stack limit. There is no Node.js module loader, `process` object, built-in `fetch` or ambient host filesystem API.

A script can still use every tool granted to it. Giving it `bash` permits commands with the host user's access. Limit the active tools and check any MCP servers. Scripting isolation alone does not make an untrusted command safe.

## Enable the tool

```sh
vamp --tools +codemode
vamp --tools read,find,codemode
```

The plugin must be enabled. A configured MCP server with CodeMode exposure can also activate the tool. To expose only the CodeMode interface for scriptable tools, set `codemode.mode` to `only` in `settings.json`. Use `codemode.inlineBudget` to include tool signatures in the system prompt. The host keeps model-only actions such as user questions outside the script. Disabled tools stay unavailable.

## Share workers

By default, two CodeMode scripts can run at once across the sessions and subagents of a vamp host. Use `VAMPYRE_CODEMODE_MAX_WORKERS` to choose a positive integer limit. Extra calls wait in arrival order. The wait counts toward `timeout_ms` and ends after at most 60 seconds. A parent awaiting a child inside CodeMode still occupies its worker. For a limit of one, launch children through the native `agent_start` tool when they also need CodeMode.

## Write a script

The tool accepts `{"code": "..."}`. The body can await calls and return a final value. `text(value)` emits intermediate output. `console.log` is recorded separately. For example, with `read` and `codemode` enabled, ask the agent to execute this body.

```js
// @options: {"timeout_ms":10000,"max_output_tokens":2000}
const paths = ["README.md", "CHANGELOG.md"]
const results = await Promise.allSettled(paths.map(path => tools.read({path})))
for (const [index, result] of results.entries()) {
  text({path: paths[index], result})
}
store("paths", paths)
```

The optional `// @options:` directive belongs on the first line. It can set a wall-clock limit for the script and its nested calls, plus a token budget for returned output. The host can interrupt a running script, including a synchronous loop.

- Use `await api("read")` for a signature or `await api({query: "files"})` for discovery. `ALL_TOOLS` lists visible tool metadata.
- `tools.name(args)` invokes the ordinary native dispatcher. Results can include `content`, `structuredContent` and `isError`. Inspect these fields when a nested call can fail.
- Use `store(key, value)` and `load(key)` for session-scoped JSON data. `store(key, undefined)` removes a value. Store changes commit on success. A failed script can still leave external effects from tools that already completed.
- Use `models.getAvailableOfType` and `models.getModelOfType` for model discovery. Calls through model helpers can incur usage on a configured account. The host supplies credentials.
- Scripts may start read-only subagents when delegation is enabled. Writer launches, arbitrary agent messaging, `ask_user`, `session_send` and recursive CodeMode calls are outside the guest API.

Nested calls appear under the parent tool in events and session history. With code previews enabled, the final result details can include a text excerpt or edit diff in each tool call’s `outputPreview` field. The limit is 8 KiB per call and 64 KiB per run. The preview omits binary data and structured-only payloads. It hides detected credentials, but other sensitive text may remain in saved sessions. Review transcripts before sharing. Previews do not change the script’s return value or add tool output to model requests.

See [MCP](mcp.md) for server exposure and [native previews](cosmic.md) for rendering.

## Classify

Use a classifier for questions about a JSON object. Add an optional `images` array of image blocks if the model takes images. This example uses the first available classifier. To select a specific model, use `await models.getModelOfType("classifier", provider, id)`. A missing model returns `undefined`.

```js
const [classifier] = await models.getAvailableOfType("classifier")
if (!classifier) throw Error("Configure a classifier first")
const result = await models.classify(classifier, {
  state: { observation: "The apple is red." },
  questions: {
    color: {
      type: "choice", instructions: "Choose the closest color.",
      criteria: { red: "Mostly red", blue: "Mostly blue" }
    }
  }
})
if (result.stopReason === "error") throw Error(result.errorMessage)
return result.answers.color
```

A `choice` question maps each label to its meaning. For `score`, supply a list of levels from lowest to highest. For `bool`, use an object with meanings for `true` and `false`. Each answer uses its question ID. Include `instructions` for every question.

## Generate images

Choose an image model and pass an array of input blocks. The only optional settings in the third argument are `size` and `aspectRatio`. Their supported values depend on the provider.

```js
const [generator] = await models.getAvailableOfType("image")
if (!generator) throw Error("Configure an image model first")
const result = await models.generateImages(generator, {
  input: [{ type: "text", text: "A red apple on a white plate" }]
}, { aspectRatio: "1:1" })
if (result.stopReason === "error") throw Error(result.errorMessage)
for (const part of result.output) {
  if (part.type === "image") image(part)
  else if (part.type === "text") text(part.text)
}
```

To use a reference image with a compatible model, add a block such as `{ type: "image", mimeType: "image/png", data: base64 }` to `input`. Pass the base64 payload without a data URL prefix. The host looks up the provider, endpoint and credentials from the registered configuration for every call.

## Worker development

Run `make worker` after editing the wrapper or guest prelude. The build downloads the pinned QuickJS-NG archive when unavailable, checks its digest and compiles the engine into the worker. `python3 tests/codemode.py` exercises isolation, timeouts, discovery, storage and nested tools. `python3 tests/models.py` exercises the model helpers with fixture providers.
