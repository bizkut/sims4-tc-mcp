"""Resource type of a tuning document, from its ``i="..."`` attribute.

Mirrors ``INSTANCE_TUNING_DEFINITIONS`` in the game's ``sims4/resources.py``
(1.130.87): the type is the FNV-32 of the name, with a few exceptions.
"""

from __future__ import annotations

from ..crypto.fnv import fnv32

_TUNING_KINDS = frozenset("""
    account_reward achievement achievement_category achievement_collection
    action animation aspiration aspiration_category aspiration_track
    away_action balloon breed broadcaster bucks_perk buff business
    business_rule call_to_action career career_event career_gig career_level
    career_track cas_menu cas_menu_item cas_preference_category
    cas_preference_group cas_preference_item cas_stories_answer
    cas_stories_question cas_stories_trait_chooser cheat_sheet clan clan_value
    club_interaction_group club_seed conditional_layer detective_clue
    developmental_milestone drama_node dynasty_seed ensemble game_ruleset
    getaway_challenge guidance_tip headline holiday_definition
    holiday_tradition household_milestone interaction lot_decoration
    lot_decoration_preset lot_tuning lunar_cycle mood narrative notebook_entry
    object object_part object_state objective open_street_director
    pie_menu_category posture rabbit_hole recipe region relationship_lock
    relbit reward role_state royalty scommodity season service_npc sickness
    sim_filter sim_info_fixup sim_template situation situation_goal
    situation_goal_set situation_job slot_type slot_type_set
    small_business_binary small_business_seed snippet social_group spell
    statistic story_arc story_chapter strategy street subroot tag_set
    template_chooser test_based_score topic trait tutorial tutorial_tip
    university university_course_data university_course_schedule
    university_major user_interface_info venue walk_by weather_event
    weather_forecast whim zone_director zone_modifier
""".split())

_EXCEPTIONS = {"relbit": 0x0904DF10, "notebook_entry": 0x9902FA76}


def tuning_resource_type(kind: str) -> int | None:
    """Resource type for ``<I i="kind">``, or None when the game has no such kind."""
    if kind not in _TUNING_KINDS:
        return None
    return _EXCEPTIONS.get(kind) or fnv32(kind, high_bit=False)
