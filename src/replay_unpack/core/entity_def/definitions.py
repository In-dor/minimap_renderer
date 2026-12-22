from lxml import etree

from .constants import ENTITIES_DEFS_PATH
from .data_types import Alias
from .entity_description import EntityDef
from .store import DefFileStore


class Definitions:
    def __init__(self, base_dir):
        self._store = DefFileStore(base_dir)
        self._alias = Alias(base_dir, store=self._store)

        self._entity_defs_by_name: dict[str, EntityDef] = {}
        self._entity_defs_by_index: dict[int, EntityDef] = {}
        self._parse(base_dir)

    def get_entity_def_by_name(self, name):
        return self._entity_defs_by_name[name]

    def get_entity_def_by_index(self, index):
        # bigworld counts entities from 1
        return self._entity_defs_by_index[index - 1]

    def _parse_entities(self, base_dir: str, entities: etree.ElementBase):
        for index, entity_section in enumerate(entities):
            rel_path = f"{ENTITIES_DEFS_PATH}/{entity_section.tag}.def"
            section = self._store.parse_xml(rel_path)
            entity_def = EntityDef(
                base_dir,
                entity_section.tag,
                section,
                self._alias,
                store=self._store,
            )

            self._entity_defs_by_name[entity_section.tag] = entity_def
            self._entity_defs_by_index[index] = entity_def

    def _parse(self, base_dir):
        root = self._store.parse_xml("scripts/entities.xml")
        self._parse_entities(base_dir, root.find("ClientServerEntities"))
