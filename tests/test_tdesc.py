"""Tests for TDESC parsing (<TuningRoot> and legacy xmlTdesc) and indexing."""

from __future__ import annotations

from sims4_mcp.tdesc import tdesc


OFFICIAL_INSTANCE_TDESC = """<?xml version="1.0" encoding="utf-8"?>
<TuningRoot>
  <!-- comment node must be ignored cleanly -->
  <Instance instance_type="buff" class="CustomBuff" parents="HasTunableEnabled">
    <Tunable name="visible" type="bool" default="True" export_modes="all"/>
    <Tunable name="duration" type="float" default="10.0" export_modes="ServerOnly"/>
    <Tunable name="buff_name" type="localized_string" export_modes="ClientOnly"/>
    <Tunable name="dual_field" type="int" export_modes="server_xml, client_binary"/>
    <TunableTuple name="ui_data" class="UiData" export_modes="Both"/>
    <TunableList name="tags" type="tag" export_modes="server_xml"/>
    <TunableEnum name="mood_type" type="MoodType" export_modes="Server">
      <Enum name="Happy"/>
      <Enum name="Focused"/>
    </TunableEnum>
    <TunableVariant name="behavior" export_modes="server_xml">
      <Tunable name="enabled"/>
      <Tunable name="disabled"/>
    </TunableVariant>
    <TunableReference name="linked_loot" type="LootActions" export_modes="server_xml"/>
  </Instance>
</TuningRoot>
"""

MODULE_TDESC = """<?xml version="1.0" encoding="utf-8"?>
<TuningRoot>
  <Module name="sims.tuning_constants" class="TuningConstants">
    <Tunable name="MAX_STACK" type="int" default="5" export_modes="server_xml"/>
  </Module>
</TuningRoot>
"""

LEGACY_TDESC = """<?xml version="1.0" encoding="utf-8"?>
<xmlTdesc xmlns="http://www.maxis.com/schema/xmlTdesc">
  <Class name="LegacyClass" super="Tuning">
    <Field name="flag" type="System.Boolean" export="Both" default="False"/>
    <Field name="kind" type="KindEnum" export="Server">
      <EnumValue name="Alpha"/>
      <EnumValue name="Beta"/>
    </Field>
  </Class>
</xmlTdesc>
"""


def test_parse_official_tuning_root_instance():
    classes = tdesc.parse_tdesc_xml(OFFICIAL_INSTANCE_TDESC)
    assert len(classes) == 1
    cls = classes[0]
    assert cls.class_name == "CustomBuff"
    assert cls.super_class == "HasTunableEnabled"

    by_name = {f.name: f for f in cls.fields}
    assert by_name["visible"].export_mode == "all"
    assert by_name["visible"].default == "True"
    assert by_name["duration"].export_mode == "server_xml"
    assert by_name["buff_name"].export_mode == "client_binary"
    assert by_name["dual_field"].export_mode == "all"
    assert by_name["ui_data"].field_type == "UiData"
    assert by_name["ui_data"].export_mode == "all"
    assert by_name["tags"].field_type == "tag"
    assert by_name["mood_type"].enum_values == ["Happy", "Focused"]
    assert by_name["behavior"].field_type == "variant"
    assert by_name["behavior"].enum_values == ["enabled", "disabled"]
    assert by_name["linked_loot"].field_type == "reference(LootActions)"
    assert cls.as_dict()["requires_simdata"] is True


def test_parse_tuning_root_module():
    classes = tdesc.parse_tdesc_xml(MODULE_TDESC)
    assert len(classes) == 1
    assert classes[0].class_name == "TuningConstants"
    assert classes[0].super_class == "Module"
    assert classes[0].fields[0].name == "MAX_STACK"
    assert classes[0].fields[0].field_type == "int"


def test_parse_legacy_xml_tdesc():
    classes = tdesc.parse_tdesc_xml(LEGACY_TDESC)
    assert len(classes) == 1
    assert classes[0].class_name == "LegacyClass"
    assert classes[0].fields[0].export_mode == "all"
    assert classes[0].fields[1].enum_values == ["Alpha", "Beta"]


def test_build_index_and_skeleton_with_tuning_root(tmp_path, monkeypatch):
    tdesc_dir = tmp_path / "tdesc"
    tdesc_dir.mkdir()
    (tdesc_dir / "CustomBuff.tdesc").write_text(
        OFFICIAL_INSTANCE_TDESC, encoding="utf-8")
    (tdesc_dir / "TuningConstants.tdesc").write_text(
        MODULE_TDESC, encoding="utf-8")
    monkeypatch.setenv("SIMS4_TDESC_DIR", str(tdesc_dir))

    count = tdesc.build_index(force=True)
    assert count >= 7  # 5 bundled + 2 parsed

    found = tdesc.query_class("custombuff")
    assert found is not None
    assert found["requires_simdata"] is True
    by_name = {f["name"]: f for f in found["fields"]}
    assert by_name["mood_type"]["enum"] == ["Happy", "Focused"]

    skeleton = tdesc.xml_skeleton("CustomBuff")
    assert skeleton is not None
    assert 'n="visible"' in skeleton   # export_mode == "all"
    assert 'n="duration"' in skeleton  # export_mode == "server_xml"
    assert 'n="buff_name"' not in skeleton  # client_binary only


def _instance(cls: str, parents: str, body: str) -> str:
    return (f'<Instance class="{cls}" instance_type="x" parents="{parents}">'
            f"{body}</Instance>")


def test_query_class_resolves_inherited_fields(tmp_path, monkeypatch):
    """TDESCs list only a class's own fields; parents are named in MRO order."""
    (tmp_path / "Base.tdesc").write_text(_instance("Base", "", (
        '<Tunable name="shown" type="int" export_modes="client_binary"/>'
        '<Tunable name="limit" type="int" default="1"/>'
        '<Tunable name="gone" type="bool"/>')), encoding="utf-8")
    (tmp_path / "Middle.tdesc").write_text(_instance("Middle", "Base", (
        '<Tunable name="limit" type="float" default="2"/>'
        '<TdescFragTag name="tests" class="TunableTestSet"/>'
        '<Deleted name="gone"/>')), encoding="utf-8")
    (tmp_path / "Leaf.tdesc").write_text(_instance("Leaf", "Middle, Base", (
        '<Tunable name="own" type="str"/>'
        '<Deleted name="tests"/>')), encoding="utf-8")
    monkeypatch.setenv("SIMS4_TDESC_DIR", str(tmp_path))
    tdesc.build_index(force=True)

    middle = {f["name"]: f for f in tdesc.query_class("Middle")["fields"]}
    assert set(middle) == {"limit", "tests", "shown"}
    assert middle["limit"]["type"] == "float"  # own definition wins
    assert "inherited_from" not in middle["limit"]
    assert middle["tests"]["type"] == "TunableTestSet"

    leaf = tdesc.query_class("Leaf")
    fields = {f["name"]: f for f in leaf["fields"]}
    assert set(fields) == {"own", "limit", "shown"}
    assert fields["limit"]["inherited_from"] == "Middle"
    assert fields["shown"]["inherited_from"] == "Base"
    assert leaf["requires_simdata"] is True  # only through Base
