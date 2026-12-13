# Intelligence workflow

```mermaid
flowchart LR
    Objective["Developer objective"] --> Discovery["Discover eligible documented GET contracts"]
    Discovery --> Draft["Draft structured cases with model or contract rules"]
    Draft --> Validate["Validate shape and endpoint membership"]
    Validate --> Review["Persist drafts for human review"]
    Review --> Runner["Execute approved case and deterministic assertions"]
    Runner --> Finding["Store redacted assertion evidence"]
    Finding --> Retrieve["Retrieve project-scoped source excerpts"]
    Retrieve --> Suggest["Generate and validate a reviewable patch"]
```

A LangGraph graph shortlists, drafts and validates contract proposals. Model outputs can choose an eligible endpoint and supply a test name, description and priority. The imported contract supplies the request example, success status and response schema. Provider calls are bounded and use explicit structured output followed by Pydantic validation.

The source index extracts Python syntax boundaries and chunks other supported text code. It stores deterministic hashed features and line references and updates only changed content. Repository search is scoped by project. GitHub integration reads an exact commit and its source tree with a bounded download. Provider analysis returns suggested edits and verifies the original text against a unique span before computing a diff.

Configure Gemini, an OpenAI-compatible endpoint, or local Ollama with the settings in `.env.example`. Source-grounded patch suggestions need both indexed source and a configured provider. The assistant can summarize stored project records when a model is unavailable. Provider contracts are documented by [Gemini](https://ai.google.dev/api/generate-content), [OpenAI](https://developers.openai.com/api/reference/resources/chat), [Ollama](https://docs.ollama.com/capabilities/structured-outputs) and [LangGraph](https://docs.langchain.com/oss/python/langgraph/graph-api).
