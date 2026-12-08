# Obsidian AI Companion

This project aims to deliver an LLM-powered Obsidian plugin meant for managing a D&D campaign.

The plugin has the following capabilities:
- TODO

It is divided into two separate programs: a TypeScript frontend and a Python backend.

## Backend

### File Structure
The file structure within the backend doesn't diverge greatly from usual backend projects. Main folders include:

- **`controllers`** – Controls HTTP routes. As of now, it only allows sending requests to the chat; in the future, functionality for fetching conversation history will be added.
- **`models`** – Further divided into `dataclasses` (containing schemas for DTOs, etc.) and `conversation_storage` (with files responsible for creating an SQLite database for storing conversations).
- **`services`** – Contains files responsible for external API calls, RAG, and most of the actual logic handled in the backend, like tool registration. It has a subfolder named `tools` in which tools for the AI assistant are defined and registered.

### Quick Guide
To successfully run the backend, go into its directory (`plugin/backend/`) and call `uv sync` to install the needed dependencies for the virtual environment. You also need to create an `.env` file at `plugin/backend/.env` with the following values (any API compatible with the OpenAI library will suffice):

```env
LLM_BASE_URL=[https://generativelanguage.googleapis.com/v1beta/openai/](https://generativelanguage.googleapis.com/v1beta/openai/)
LLM_API_KEY=your_api_key_here
LLM_MODEL=gemini-4-hydrogen
LLM_MAX_HISTORY=30
VAULT_PATH=../../vault
STATBLOCK_OUTPUT_FOLDER=3. Bestiariusz
```

You can run the server with:
```bash
uv run uvicorn main:app --reload --port 8000
```

Swagger should be available at `http://localhost:8000/docs`.

### Good Practices to Follow

- **Adding new assistant tools:** For any logic needed for the agent to operate (calling APIs, etc.), create a separate service file. Create a registration file in `services/tools`, and remember to add the registration in `main.py`.
- **Upgrading RAG:** Keep all indexing, embedding, etc. within `services/VaultService.py`. If a functionality is more advanced, move it to a separate service responsible only for it.
- **Adding new endpoints:** Make sure any controller file is responsible for only one kind of data handling (like communication with the LLM or chat history). Create all data models as dataclasses within `models/dataclasses`.
- **Switching LLM providers:** For now, switching LLM providers should be done only by modifying the `.env` file.