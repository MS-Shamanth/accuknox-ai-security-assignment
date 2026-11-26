# Assignment 2

1. [Self-rating](#1-self-rating)
2. [Key architectural components of an LLM chatbot](#2-key-architectural-components-of-an-llm-chatbot)
3. [Vector databases, and choosing one](#3-vector-databases-and-choosing-one)

## 1. Self-rating

A = can code independently, B = can code under supervision, C = little or no understanding.

| Area | Rating | Why |
|---|---|---|
| LLM | **A** | I've built LLM features end to end: question generation and answer scoring with the Mistral API in [InterviewSim](https://github.com/MS-Shamanth/Interview_Simulator), a step-by-step verification loop around a local Qwen model (via Ollama) in [Neuro-Symbolic-Agent](https://github.com/MS-Shamanth/Neuro-Symbolic-Agent), and a LoRA fine-tune of Qwen2.5-0.5B-Instruct with Unsloth and TRL's `SFTTrainer` in [RecallTrace](https://github.com/MS-Shamanth/recalltrace-openenv). |
| Deep Learning | **B** | I've trained models with TensorFlow/Keras and fine-tuned a small LLM, but I haven't designed a new architecture or run large training jobs on my own. I'd want a senior engineer reviewing those decisions. |
| AI | **A** | Agents and reasoning systems: an RL environment where an investigator agent and an adversary improve by playing against each other (RecallTrace), and an ACT-R-style rule-based controller that checks LLM reasoning (Neuro-Symbolic-Agent). |
| ML | **A** | The full classical workflow: cleaning, feature engineering, comparing models and evaluating them properly (AgriPredict, and financial-risk modelling during my Infosys Springboard internship). |

## 2. Key architectural components of an LLM chatbot

To keep this concrete, I'll design one specific bot: an internal help-desk assistant for a company's engineers. It answers questions from internal docs and runbooks, and it can do a few things on the user's behalf, like checking a ticket or raising an access request.

A bot that only relays messages to a model API needs three parts: a UI, a backend and the model. The rest of the components below come in once the bot answers from private data and takes actions.

```mermaid
flowchart TB
    user([User]) --> ui["Chat UI<br/>web or Slack, streams tokens"]
    ui --> gw["API gateway<br/>SSO, rate limits, token budgets"]
    gw --> orch["Orchestrator<br/>input checks, prompt building,<br/>tool loop, output checks"]

    orch --> ret["Retriever<br/>hybrid search + rerank"]
    orch --> mg["Model gateway"]
    orch --> exec["Tool executor"]
    orch <--> mem[("Conversation<br/>store")]

    ret --> vdb[("Vector DB")]
    mg --> llm["LLM<br/>hosted API or self-hosted"]
    exec --> apps["Internal APIs / MCP servers<br/>tickets, IAM, status"]

    docs["Docs, runbooks, wiki"] --> ingest["Ingestion (offline)<br/>parse, chunk, embed"] --> vdb

    orch -.-> obs["Tracing, evals, audit log"]
```

### Chat UI and API gateway

The UI is a web widget or a Slack/Teams app. It streams tokens as they're generated (server-sent events or WebSockets), because waiting several seconds for a complete answer feels broken. It also has to treat model output as untrusted: HTML is escaped, and images or links in the output aren't loaded automatically. A markdown image that points at an attacker's server, with data packed into the URL, is a well-known way to get data out of chat apps.

The gateway authenticates the user through SSO, enforces rate limits and a per-user token budget, caps message size and assigns a conversation ID. Every permission check later in the pipeline uses the identity established here. The model never gets to decide who the user is.

### Orchestrator

This is the application logic. It can be plain backend code (FastAPI, for example), or a framework like LangGraph or LlamaIndex once the flow has many branches. For each turn it loads the conversation, runs input checks, decides whether to retrieve documents, builds the prompt, calls the model, executes any tool calls the model asks for (with a cap on the number of steps), runs output checks and saves the turn. I'd start with plain code, because it keeps the exact prompt visible and that makes debugging far easier.

The prompt has a fixed structure: a system prompt (role, rules, how to cite sources, when to say "I don't know"), the retrieved passages inside clear delimiters, the recent conversation and the tool definitions. Each part gets a token budget, so a long retrieval result can't push the instructions out of the context window. Prompts are versioned and tested like code.

### The model

Either a hosted API (OpenAI, Anthropic, Google, Mistral) or an open-weights model (Llama, Qwen, Mistral, gpt-oss) served with vLLM or Ollama. The choice trades answer quality against latency, cost per token and where the data is allowed to go. A company that can't send internal documents to a third party has to self-host. Either way I'd put a thin model gateway in front. It makes it possible to switch providers, send easy questions to a cheaper model, enforce token limits and log every call in one place.

### Knowledge: retrieval-augmented generation (RAG)

The model has never seen the company's internal docs, so the relevant parts are fetched and placed in the prompt.

Offline, an ingestion job pulls documents from their sources, parses them, splits them into chunks of a few hundred tokens along headings, embeds each chunk and stores it in a vector database. Every chunk carries metadata: its source, section, last update, and which groups may read it.

At question time the retriever first rewrites the latest message into a standalone query using the conversation ("what about staging?" becomes "how do I get access to the staging cluster?"). It then runs hybrid search, embeddings plus keyword search, because error codes and hostnames are exact strings that embeddings handle badly. The user's permissions are applied as a filter inside that search. A cross-encoder reranks the top 20 to 30 results down to about five, and those go into the prompt with IDs the answer can cite.

### Memory

The last few turns go into the prompt as they are, and older turns get summarised. Conversation state lives in Redis or Postgres, keyed by conversation ID. Long-term memory about a user is optional and needs care: anything stored there is replayed into future prompts, so a poisoned memory keeps working long after the conversation that planted it.

### Tools

The model gets JSON schemas for a few functions (or an MCP server's tool list) and replies with structured calls. The tool executor validates the arguments against the schema and calls the real system with the user's own credentials, not a shared service account. Anything that changes state, like raising an access request, needs the user to confirm it first.

### Guardrails

On the way in: a prompt-injection classifier, PII detection (Microsoft Presidio, for example) and topic limits. Retrieved passages and tool results get the same suspicion as user input, because that's how indirect prompt injection arrives. On the way out: redact secrets and personal data, check that cited sources exist, and block content that breaks policy. Classifiers like Llama Guard help, but they're probabilistic. The real guarantees come from permissions and confirmation steps that still hold when the model has been fooled.

### Observability and evaluation

Every turn is traced: prompt version, retrieved chunk IDs, tool calls, tokens, latency and cost (Langfuse or OpenTelemetry). A fixed set of real questions with expected answers runs on every change to the prompt, model or chunking. It measures two things separately: whether retrieval found the right passages, and whether the answer is grounded in them. Red-team suites (promptfoo, garak) run in CI, and thumbs-up/down feedback from users turns into new test cases.

### One request, end to end

An engineer asks: "How do I get access to the staging Kubernetes cluster?"

1. The gateway checks her SSO session and rate limit, and passes the message on with her user ID and groups.
2. The orchestrator loads the recent turns and runs the input checks.
3. The retriever searches only the documents her groups can read and, after reranking, returns five passages. One of them is the "Requesting cluster access" runbook.
4. The model answers with the steps, cites the runbook, and proposes a tool call: `create_access_request(cluster="staging", role="developer")`.
5. The executor validates the arguments and shows her a confirmation button instead of running the call. She confirms, and the request is filed under her own identity.
6. Output checks run, the answer streams back, and the whole turn (passages, tool call, tokens, latency) is written to the trace.

### Security

Most of the hard problems in this design are security problems. The [OWASP Top 10 for LLM Applications, 2026 edition](https://github.com/GenAI-Security-Project/GenAI-LLM-Top10/tree/main/2026/final) is a good checklist. These are the entries that matter most here:

| OWASP LLM 2026 | Where it shows up in this design | What I'd do |
|---|---|---|
| LLM01 Prompt Injection | User messages, and more dangerously, retrieved docs and tool output | Keep instructions and data in separate, delimited parts of the prompt, and limit what a hijacked model can do (the next rows) |
| LLM02 Sensitive Information Disclosure | RAG returns a document the user can't normally open; PII lands in logs | Apply document permissions inside the retrieval query; redact before logging |
| LLM03 Excessive Agency | Tools running with broad service credentials | User-scoped credentials, an allow-list of tools, confirmation for writes, a step limit |
| LLM06 Unbounded Consumption | Huge inputs, tool loops, scripted abuse | Rate limits, token budgets, a cap on tool calls per turn |
| LLM08 Hidden Context Exposure | Users extracting the system prompt and tool schemas | Assume the system prompt is public: no secrets and no access rules in it |
| LLM09 Vector and Embedding Weaknesses | Poisoned documents; one team's documents showing up in another team's search | Ingest only from trusted sources and keep provenance; filter inside the vector search |
| LLM10 Improper Output Handling | Model output rendered as HTML, or passed to a shell or SQL | Escape output, never execute it, give tools typed parameters |

Another idea I keep coming back to is what Simon Willison calls the [lethal trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/). If an agent has access to private data, reads untrusted content and has some way to send data out, an attacker can trick it into leaking that data, and he argues that filters can't reliably stop it. So the design should remove at least one of the three. For this bot that means no free-form outbound requests: tools can only call a fixed list of internal systems, and the UI doesn't load external images or links that come from model output.

### How I'd build it

1. Model, system prompt and an evaluation set of about 100 real questions with expected answers. Without the eval set, every later change is a guess.
2. Retrieval with citations, measured separately from answer quality.
3. Tools, read-only first, then actions behind confirmation.
4. Guardrails, tracing and dashboards, then a red-team pass before opening it up beyond a pilot group.

## 3. Vector databases, and choosing one

### What they are

An embedding model turns a piece of text (or an image, or code) into a fixed-length list of numbers, a vector, placed so that things with similar meaning end up close together. "Pod stuck in ImagePullBackOff" and "container can't download its image" share almost no words but land near each other.

A vector database stores these vectors with an ID and metadata, and answers one question fast: which stored vectors are nearest to this query vector? "Nearest" means highest cosine similarity or dot product, or smallest Euclidean distance. Around that it adds what you'd expect from a database: inserts, updates and deletes, filters on the metadata, persistence, replication and access control.

The special machinery exists because of cost. Exact search compares the query with every stored vector. For 10 million vectors of 768 dimensions that's about 7.7 billion multiply-adds per query, which is fine for a hundred thousand documents but too slow at tens of millions with many queries per second. So vector databases use approximate nearest neighbour (ANN) indexes, which give up a little recall for a large speedup.

### How the indexes work

- **HNSW** ([Malkov and Yashunin](https://arxiv.org/abs/1603.09320)) builds a layered graph where every vector is linked to its close neighbours. A search enters at the sparse top layer and walks greedily towards the query, dropping one layer at a time. It's fast with high recall, which is why most vector databases default to it, but the graph and the vectors want to sit in RAM.
- **IVF** (inverted file) groups the vectors into clusters with k-means and scans only the few clusters closest to the query. It needs less memory and builds faster; recall depends on how many clusters you probe.
- **Quantization** shrinks the vectors themselves. Scalar quantization stores each float32 as an int8 (4x smaller), product quantization encodes slices of each vector with small codebooks, and binary quantization keeps one bit per dimension (32x smaller). Engines usually search the compressed vectors, then rescore the best candidates with the originals.
- **Disk-based graphs** (DiskANN and similar) keep most of the index on SSD, for collections that don't fit in memory.

Memory arithmetic decides a lot of the hardware. 10 million 768-dimensional float32 vectors take 30.7 GB before any index overhead, about 7.7 GB as int8, and under 1 GB as binary.

### What matters besides the index

- **Filtering.** Real queries are rarely "nearest neighbours, full stop". They're "nearest neighbours where tenant = X and the alert is from the last 90 days". If the engine searches first and filters afterwards, results go missing. The [pgvector docs](https://github.com/pgvector/pgvector) give a concrete case: with a filter that matches 10% of rows and HNSW's default candidate list of 40, you get back about 4 rows on average. Engines that apply the filter during the graph search don't have this problem.
- **Hybrid search.** Embeddings are weak at exact strings like CVE IDs, file paths, error codes and IP addresses. Running keyword search (BM25, or sparse vectors) next to vector search and fusing the two rankings, for example with reciprocal rank fusion, fixes most of that.
- **The rest:** how updates and deletes behave, multitenancy, backups, access control, and how much work the thing is to run.

### A hypothetical problem: alert triage for a runtime security product

When a runtime alert fires (a shell spawned inside a web server's container, or a process reading `/etc/shadow`), an assistant pulls the most similar past alerts from the same customer, along with how analysts resolved them, plus related runbook sections and MITRE ATT&CK techniques. An LLM then drafts a triage note for the analyst.

What I'm assuming about the system:

| | |
|---|---|
| Tenants | About 300 customers, very uneven: a few have millions of alerts, most have a few thousand |
| Data | About 40 million alert embeddings after deduplication, growing by about 3 million a month, kept for 12 months. Plus about 200,000 shared knowledge chunks (runbooks, ATT&CK) |
| Embeddings | 768 dimensions, from an open-weights model running inside the deployment, because alert data can't be sent to an external API |
| Queries | Top 10 similar alerts for one tenant, filtered by time range, severity and cluster. Must also match exact strings like process paths and CVE IDs |
| Latency | p95 under 100 ms for retrieval, at about 50 queries per second during alert bursts |
| Isolation | A customer must never get another customer's alerts, directly or by inference |
| Deployment | Our cloud, and inside customers' own Kubernetes clusters, including air-gapped ones |
| Lifecycle | Expired alerts deleted continuously; all of a customer's data deleted when they leave |

### Options I looked at

| Option | What it is | Fit for this problem |
|---|---|---|
| FAISS | A library of ANN indexes from Meta, not a database | I'd have to build persistence, filtering, tenancy and replication around it myself |
| Chroma | A simple open-source vector store | Great for prototypes; not what I'd run with 40M vectors across 300 tenants |
| pgvector | A Postgres extension (HNSW and IVFFlat indexes) | A strong option: SQL, transactions, and Postgres row-level security for tenant isolation. Filtered search needs iterative index scans or per-tenant partitions, and at 40M+ vectors I'd expect a lot of tuning |
| Qdrant | An open-source vector database written in Rust (Apache 2.0) | Filter-aware HNSW, tenant-aware storage, hybrid search, quantization; runs as one container |
| Weaviate | An open-source vector database written in Go | Built-in hybrid search and native multi-tenancy. A close second |
| Milvus | A distributed vector database built for billions of vectors | Handles the scale easily, but a cluster also needs etcd and object storage, which is a lot to ship into every customer environment |
| Pinecone | A fully managed service | Can't run inside an air-gapped customer cluster |
| OpenSearch / Elasticsearch | Search engines with k-NN support | Worth considering if the SOC already runs one for logs; heavy if it's only for this |

### My choice: Qdrant

1. **Filters don't wreck recall.** Qdrant builds payload indexes and uses them during the HNSW search. It adds filter-aware links to the graph and uses the index to estimate how selective a filter is before choosing a search strategy ([indexing docs](https://qdrant.tech/documentation/manage-data/indexing/)). Marking `tenant_id` as a tenant index (`is_tenant: true`) also makes it store each tenant's vectors together, so one tenant's data is read sequentially instead of with random seeks.
2. **Uneven tenants.** With tiered multitenancy (since v1.16), small tenants share a shard and a large tenant can be promoted to its own dedicated shard without changes to the application ([multitenancy docs](https://qdrant.tech/documentation/manage-data/multitenancy/)). That fits "a few huge customers and many small ones".
3. **Exact strings.** It supports BM25 and sparse vectors next to dense vectors, and fuses them in one query. Since v1.19 it can also keep the BM25/IDF statistics per tenant. Without that, term statistics are shared across a shard, so one customer's data shifts another customer's scores. That's a relevance problem and also a small side channel between tenants.
4. **Memory.** 40 million 768-dimensional vectors are about 123 GB as float32. With int8 scalar quantization kept in RAM and the originals on disk for rescoring, the vectors need about 31 GB of RAM, plus a few GB for the graph.
5. **Deployment.** It's a single container image with a Helm chart and an Apache 2.0 licence, so the same build ships to our cloud, customer clusters and air-gapped sites.

### Risks, and how I'd handle them

- **Tenant isolation depends on our code.** Qdrant's access tokens can be scoped to a collection, read-only or read-write, but not to a tenant inside a shared collection ([security docs](https://qdrant.tech/documentation/security/)). So in a shared collection the `tenant_id` filter is enforced by our retrieval service. I'd make that service the only thing that can reach Qdrant, take `tenant_id` from the authenticated request (never from the prompt or anything the model generates), and keep tests that try to read across tenants. Customers who need hard isolation get their own collection and their own key.
- **Embeddings are sensitive data.** [Morris et al. (2023)](https://arxiv.org/abs/2310.06816) showed that text can often be reconstructed from its embedding; their method recovered 92% of 32-token inputs exactly. So the vectors get the same protection as the alerts: TLS, encryption at rest, audit logging, retention limits, and deletion by `tenant_id` when a customer leaves.
- **Poisoned content.** Attackers control part of what ends up in an alert: process names, command lines, file paths. A crafted alert can come back later as "context" for the LLM and carry instructions. Retrieved text is treated as data in the prompt, and every point keeps its provenance.

### How I'd check the decision

Before committing, I'd run a short benchmark on a few million real, anonymised alerts, with Qdrant and with pgvector partitioned by tenant. I'd measure recall@10 against exact search with tenant and time filters applied, p95 latency at the target load, RAM per million vectors with and without quantization, ingest rate, and how long it takes to delete one tenant's data. If pgvector comes close, I'd pick it, because one less database to run and secure is worth a lot.

## References

- OWASP GenAI Security Project, [Top 10 for LLM Applications 2026](https://github.com/GenAI-Security-Project/GenAI-LLM-Top10/tree/main/2026/final)
- Simon Willison, [The lethal trifecta for AI agents](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) (June 2025)
- Y. Malkov and D. Yashunin, [Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs](https://arxiv.org/abs/1603.09320)
- J. Morris et al., [Text Embeddings Reveal (Almost) As Much As Text](https://arxiv.org/abs/2310.06816), EMNLP 2023
- [pgvector README](https://github.com/pgvector/pgvector): filtering, iterative index scans, multitenancy
- Qdrant documentation: [indexing](https://qdrant.tech/documentation/manage-data/indexing/), [multitenancy](https://qdrant.tech/documentation/manage-data/multitenancy/), [security](https://qdrant.tech/documentation/security/)
