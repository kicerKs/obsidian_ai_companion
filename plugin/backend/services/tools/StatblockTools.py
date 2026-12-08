from services.StatblockService import StatblockService
from services.ToolRegistry import ToolRegistry


def register_statblock_tools(registry: ToolRegistry, statblock_service: StatblockService) -> None:
    def transcribe_statblock_image(
        image_path: str,
        monster_name: str | None = None,
        min_h: int | None = None,
    ) -> str:
        return statblock_service.transcribe_image(
            image_path=image_path,
            monster_name=monster_name,
            min_h=min_h,
        )

    registry.register(
        {
            "type": "function",
            "function": {
                "name": "transcribe_statblock_image",
                "description": (
                    "Read a D&D 5e monster statblock image from the Obsidian vault using the CRNN OCR model, "
                    "save the resulting Fantasy Statblocks Markdown note into the designated bestiary folder "
                    f"('{statblock_service.output_folder}'), and return the saved path, generated statblock, "
                    "parsed fields, and raw OCR lines."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "image_path": {
                            "type": "string",
                            "description": (
                                "Path to the image relative to the vault root (e.g. 'z_Assets/goblin.png') "
                                "or an unambiguous filename in the vault. Use list_vault_images first if unsure."
                            ),
                        },
                        "monster_name": {
                            "type": "string",
                            "description": "Optional explicit creature name to override the OCR-detected name.",
                        },
                        "min_h": {
                            "type": "integer",
                            "description": (
                                "Optional minimum text line height in pixels for line detection. "
                                "Raise if decorative lines are read as text; lower if text lines are missed."
                            ),
                        },
                    },
                    "required": ["image_path"],
                },
            },
        },
        transcribe_statblock_image,
    )
