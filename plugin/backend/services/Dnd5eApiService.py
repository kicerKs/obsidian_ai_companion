import json
import os
import re
from typing import Any

import httpx

DEFAULT_DND5E_API_BASE_URL = "https://www.dnd5eapi.co/api"
VALID_RULESETS = {"2014", "2024"}
MAX_LIST_RESULTS = 25
MAX_DETAIL_CHARS = 4500

SRD_CATEGORIES = [
    "ability-scores",
    "alignments",
    "backgrounds",
    "classes",
    "damage-types",
    "equipment-categories",
    "feats",
    "features",
    "languages",
    "magic-schools",
    "poisons",
    "proficiencies",
    "races",
    "skills",
    "species",
    "subclasses",
    "subraces",
    "subspecies",
    "traits",
    "weapon-mastery-properties",
    "weapon-properties",
]


class Dnd5eApiService:
    """Client for querying the public D&D 5e SRD API (dnd5eapi.co)."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 15.0,
        client: httpx.Client | None = None,
    ):
        self.base_url = (base_url or os.getenv("DND5E_API_BASE_URL", DEFAULT_DND5E_API_BASE_URL)).rstrip("/")
        self._client = client or httpx.Client(timeout=timeout, follow_redirects=True)

    @staticmethod
    def _normalize_ruleset(ruleset: str | None) -> str:
        rs = (ruleset or "2014").strip()
        if rs not in VALID_RULESETS:
            raise ValueError(f"Invalid ruleset '{rs}'. Supported rulesets: 2014, 2024.")
        return rs

    @staticmethod
    def _slugify(text: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
        return slug

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        url = f"{self.base_url}/{path.lstrip('/')}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        try:
            resp = self._client.get(url, params=clean_params or None)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"D&D 5e API request failed for '{url}': {exc}") from exc

        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise RuntimeError(f"D&D 5e API returned HTTP {resp.status_code} for '{url}'.")
        return resp.json()

    def _resolve_and_fetch(
        self,
        ruleset: str,
        endpoint: str,
        query: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        """Try exact slug lookup when a query is given; otherwise search the list endpoint."""
        clean_query = (query or "").strip()
        if clean_query and not params:
            slug = self._slugify(clean_query)
            if slug:
                exact = self._get_json(f"{ruleset}/{endpoint}/{slug}")
                if exact is not None:
                    return exact, []

        search_params = dict(params or {})
        if clean_query:
            search_params["name"] = clean_query

        listing = self._get_json(f"{ruleset}/{endpoint}", params=search_params)
        results = (listing or {}).get("results", [])

        # If server-side ?name= didn't exist or returned nothing, fallback to local substring filter if unfiltered
        if not results and clean_query and "name" in search_params and len(search_params) == 1:
            full_listing = self._get_json(f"{ruleset}/{endpoint}")
            all_items = (full_listing or {}).get("results", [])
            q_lower = clean_query.lower()
            results = [
                item for item in all_items
                if q_lower in item.get("name", "").lower() or q_lower in item.get("index", "").lower()
            ]

        if len(results) == 1:
            index = results[0].get("index")
            if index:
                detail = self._get_json(f"{ruleset}/{endpoint}/{index}")
                if detail is not None:
                    return detail, []

        return None, results

    @staticmethod
    def _format_list(title: str, results: list[dict[str, Any]], ruleset: str) -> str:
        if not results:
            return f"No {title} found in D&D 5e ({ruleset}) SRD."
        total = len(results)
        shown = results[:MAX_LIST_RESULTS]
        lines = [f"Found {total} {title} in D&D 5e ({ruleset}) SRD:"]
        for item in shown:
            extra = f" (level {item['level']})" if "level" in item else ""
            lines.append(f"- {item.get('name', item.get('index'))} [index: {item.get('index')}]{extra}")
        if total > MAX_LIST_RESULTS:
            lines.append(f"... and {total - MAX_LIST_RESULTS} more. Narrow your query to see specific entries.")
        return "\n".join(lines)

    @staticmethod
    def _format_monster(m: dict[str, Any]) -> str:
        ac_parts = []
        for entry in m.get("armor_class", []):
            val = entry.get("value")
            ac_type = entry.get("type")
            ac_parts.append(f"{val} ({ac_type})" if ac_type else str(val))
        ac_str = ", ".join(ac_parts) if ac_parts else str(m.get("armor_class", ""))

        speed = ", ".join(f"{k} {v}" for k, v in (m.get("speed") or {}).items())
        senses = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in (m.get("senses") or {}).items())

        profs = []
        for p in m.get("proficiencies", []):
            pname = (p.get("proficiency") or {}).get("name", "")
            pval = p.get("value")
            if pname:
                profs.append(f"{pname} +{pval}" if isinstance(pval, int) and pval >= 0 else f"{pname} {pval}")

        lines = [
            f"# {m.get('name')} ({m.get('index')})",
            f"{m.get('size', '')} {m.get('type', '')}, {m.get('alignment', '')}".strip(" ,"),
            f"AC: {ac_str} | HP: {m.get('hit_points')} ({m.get('hit_dice', '')}) | Speed: {speed}",
            (
                f"STR {m.get('strength')} | DEX {m.get('dexterity')} | CON {m.get('constitution')} | "
                f"INT {m.get('intelligence')} | WIS {m.get('wisdom')} | CHA {m.get('charisma')}"
            ),
            f"CR: {m.get('challenge_rating')} ({m.get('xp')} XP) | Proficiency Bonus: +{m.get('proficiency_bonus')}",
        ]
        if profs:
            lines.append(f"Proficiencies: {', '.join(profs)}")
        if m.get("damage_vulnerabilities"):
            lines.append(f"Damage Vulnerabilities: {', '.join(m['damage_vulnerabilities'])}")
        if m.get("damage_resistances"):
            lines.append(f"Damage Resistances: {', '.join(m['damage_resistances'])}")
        if m.get("damage_immunities"):
            lines.append(f"Damage Immunities: {', '.join(m['damage_immunities'])}")
        if m.get("condition_immunities"):
            conds = [c.get("name", c.get("index", "")) for c in m["condition_immunities"]]
            lines.append(f"Condition Immunities: {', '.join(conds)}")
        if senses:
            lines.append(f"Senses: {senses}")
        if m.get("languages"):
            lines.append(f"Languages: {m['languages']}")

        for section_key, section_title in [
            ("special_abilities", "Special Abilities"),
            ("actions", "Actions"),
            ("reactions", "Reactions"),
            ("legendary_actions", "Legendary Actions"),
        ]:
            entries = m.get(section_key) or []
            if entries:
                lines.append(f"\n## {section_title}")
                for entry in entries:
                    lines.append(f"- **{entry.get('name')}**: {entry.get('desc', '')}")

        return "\n".join(lines)[:MAX_DETAIL_CHARS]

    @staticmethod
    def _format_spell(s: dict[str, Any]) -> str:
        school = (s.get("school") or {}).get("name", "")
        classes = ", ".join(c.get("name", "") for c in (s.get("classes") or []))
        components = ", ".join(s.get("components") or [])
        if s.get("material"):
            components += f" ({s['material']})"
        level_label = "Cantrip" if s.get("level") == 0 else f"Level {s.get('level')}"
        tags = []
        if s.get("concentration"):
            tags.append("Concentration")
        if s.get("ritual"):
            tags.append("Ritual")

        lines = [
            f"# {s.get('name')} ({s.get('index')})",
            f"{level_label} {school}" + (f" [{', '.join(tags)}]" if tags else ""),
            f"Casting Time: {s.get('casting_time')} | Range: {s.get('range')} | Duration: {s.get('duration')}",
            f"Components: {components}",
        ]
        if classes:
            lines.append(f"Classes: {classes}")
        if s.get("desc"):
            lines.append("\n" + "\n\n".join(s["desc"]))
        if s.get("higher_level"):
            lines.append("\nAt Higher Levels: " + " ".join(s["higher_level"]))
        return "\n".join(lines)[:MAX_DETAIL_CHARS]

    @staticmethod
    def _format_generic(item: dict[str, Any]) -> str:
        cleaned = {k: v for k, v in item.items() if k not in {"url", "updated_at"}}
        text = json.dumps(cleaned, ensure_ascii=False, indent=2)
        if len(text) > MAX_DETAIL_CHARS:
            return text[:MAX_DETAIL_CHARS] + "\n... [truncated]"
        return text

    def lookup_monster(
        self,
        query: str | None = None,
        challenge_rating: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        rs = self._normalize_ruleset(ruleset)
        params: dict[str, Any] = {}
        if challenge_rating is not None and str(challenge_rating).strip():
            params["challenge_rating"] = str(challenge_rating).strip()
        if query and params:
            params["name"] = query.strip()

        detail, results = self._resolve_and_fetch(rs, "monsters", query=query, params=params or None)
        if detail is not None:
            return self._format_monster(detail)
        return self._format_list("monsters", results, rs)

    def lookup_spell(
        self,
        query: str | None = None,
        level: int | None = None,
        school: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        rs = self._normalize_ruleset(ruleset)
        params: dict[str, Any] = {}
        if level is not None:
            params["level"] = level
        if school:
            params["school"] = self._slugify(school)
        if query and params:
            params["name"] = query.strip()

        detail, results = self._resolve_and_fetch(rs, "spells", query=query, params=params or None)
        if detail is not None:
            return self._format_spell(detail)
        return self._format_list("spells", results, rs)

    def lookup_rule_or_condition(
        self,
        query: str,
        kind: str = "auto",
        ruleset: str = "2014",
    ) -> str:
        rs = self._normalize_ruleset(ruleset)
        clean_kind = (kind or "auto").strip().lower()
        if clean_kind not in {"auto", "rule", "condition"}:
            raise ValueError("kind must be 'auto', 'rule', or 'condition'.")

        sections: list[str] = []
        if clean_kind in {"auto", "condition"}:
            detail, results = self._resolve_and_fetch(rs, "conditions", query=query)
            if detail is not None:
                desc = "\n".join(detail.get("desc") or [])
                return f"# Condition: {detail.get('name')} ({detail.get('index')})\n{desc}"
            if results:
                sections.append(self._format_list("conditions", results, rs))

        if clean_kind in {"auto", "rule"}:
            # 2024 endpoint currently does not expose /rules; fall back to 2014 rules
            rule_rs = "2014" if rs == "2024" else rs
            detail, results = self._resolve_and_fetch(rule_rs, "rules", query=query)
            if detail is not None:
                desc = detail.get("desc") or ""
                if isinstance(desc, list):
                    desc = "\n".join(desc)
                return f"# Rule: {detail.get('name')} ({detail.get('index')})\n{desc}"[:MAX_DETAIL_CHARS]
            if results:
                sections.append(self._format_list("rules", results, rule_rs))

        if sections:
            return "\n\n".join(sections)
        return f"No matching rules or conditions found for '{query}'."

    def lookup_item(
        self,
        query: str,
        kind: str = "auto",
        ruleset: str = "2014",
    ) -> str:
        rs = self._normalize_ruleset(ruleset)
        clean_kind = (kind or "auto").strip().lower()
        if clean_kind not in {"auto", "equipment", "magic-item"}:
            raise ValueError("kind must be 'auto', 'equipment', or 'magic-item'.")

        sections: list[str] = []
        if clean_kind in {"auto", "equipment"}:
            detail, results = self._resolve_and_fetch(rs, "equipment", query=query)
            if detail is not None:
                return self._format_generic(detail)
            if results:
                sections.append(self._format_list("equipment", results, rs))

        if clean_kind in {"auto", "magic-item"}:
            detail, results = self._resolve_and_fetch(rs, "magic-items", query=query)
            if detail is not None:
                return self._format_generic(detail)
            if results:
                sections.append(self._format_list("magic items", results, rs))

        if sections:
            return "\n\n".join(sections)
        return f"No matching equipment or magic items found for '{query}' in D&D 5e ({rs}) SRD."

    def lookup_srd_resource(
        self,
        category: str,
        query: str | None = None,
        ruleset: str = "2014",
    ) -> str:
        rs = self._normalize_ruleset(ruleset)
        cat = self._slugify(category)
        if cat not in SRD_CATEGORIES:
            raise ValueError(f"Unsupported category '{category}'. Available: {', '.join(SRD_CATEGORIES)}")

        detail, results = self._resolve_and_fetch(rs, cat, query=query)
        if detail is not None:
            return self._format_generic(detail)
        return self._format_list(cat.replace("-", " "), results, rs)
