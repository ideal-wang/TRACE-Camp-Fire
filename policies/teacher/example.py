"""S6. Check the preparation gate between the resident's plan and recorded driving."""
import argparse
import csv
import math
import re
import sys
from datetime import datetime, timedelta
import json
from pathlib import Path
from string import Template
from preparation import TeacherRules, FinalActionPlan, ActionState, EvacuationReadinessState

HERE = Path(__file__).resolve().parent


def build_prompt(stage, fields):
    """Render the archived template with externally supplied, preformatted fields."""
    if stage not in STAGES:
        raise ValueError(stage)
    return Template((HERE/"templates"/(stage+".txt")).read_text(encoding="utf-8")).substitute(fields)


STAGES = ("cognition", "dialogue", "action")


def prompts():
    """Read each recorded prompt verbatim, excluding Markdown delimiters."""
    source = (HERE / "TRACE_S6_Full_Prompts.md").read_bytes().decode("utf-8")
    blocks = re.findall(r"^```text\n(.*?)\n```$", source, flags=re.M | re.S)
    return dict(zip(STAGES, blocks, strict=True))


def check_prompts(row):
    texts = prompts()
    fields = json.loads((HERE / "example_fields.json").read_bytes())
    for stage in STAGES:
        if build_prompt(stage, fields[stage]) != texts[stage]:
            raise ValueError(f"Template did not reproduce the recorded {stage} input")
    print("S6 reproduced the exact cognition, dialogue and action prompts from templates.")
    def value(stage, section):
        return json.loads(texts[stage].split("[" + section + "]", 1)[1].strip().splitlines()[0])
    persona = {t.split("[PERSONA]", 1)[1].strip().splitlines()[0] for t in texts.values()}
    if len(persona) != 1 or "Time: 08:00." not in texts["cognition"]:
        raise ValueError("Expected the same resident at the S6 decision step")
    if (row["source_run"], row["agent_id"], row["minute"]) != ("memory", "01002", "90"):
        raise ValueError("Unexpected S6 decision key")
    state = value("action", "CURRENT INTERNAL STATE")
    intent = value("action", "OWN PROVISIONAL INTENTION")
    if state != value("dialogue", "CURRENT INTERNAL STATE") or intent != value("dialogue", "OWN PROVISIONAL INTENTION"):
        raise ValueError("State or intention differs between dialogue and action")
    for key in ("intent_type", "urgency", "dialogue_need", "dialogue_goal"):
        if intent[key] != row[key]:
            raise ValueError("Unmatched intention field " + key)
    for label, field, delta in [("Panic Level","panic_level","panic_delta"),
                                 ("Normalcy Bias","normalcy_bias","normalcy_delta"),
                                 ("Confusion","confusion","confusion_delta")]:
        before = float(re.search(r"- " + label + r": ([\d.]+)", texts["cognition"])[1])
        if not math.isclose(state[field] - before, float(row[delta]), abs_tol=1e-10):
            raise ValueError("Unmatched state change " + label)
    history = value("action", "DIALOGUE HISTORY")
    if (value("dialogue","INCOMING VERBAL MESSAGES THIS ROUND") != history[:1]
            or history[1]["sender_id"] != row["agent_id"]):
        raise ValueError("Unmatched dialogue turns")
    if row["physical_action"] not in value("action", "VALID PHYSICAL ACTIONS"):
        raise ValueError("The proposed action was unavailable")
    if len(value("action", "ANONYMIZED EVACUATION EXIT CANDIDATES")) != 5:
        raise ValueError("Expected five exit candidates")
    print("S6 checked the three prompt inputs against the linked decision.")


def verify():
    state = json.loads((HERE/"example_state.json").read_bytes())
    with (HERE.parent/"example.csv").open(encoding="utf-8-sig", newline="") as f:
        plans = {int(r["step"]):r for r in csv.DictReader(f)}
    check_prompts(plans[5])
    resident = TeacherRules()
    resident.id = state["resident"]
    resident.evacuation_capacity = dict(vehicle_ownership=state["has_vehicle"],
                                        independent_evacuation=state["independent"])
    resident.relationships_by_id = state["has_relationships"]  # Used only as a Boolean.
    resident.status = "NORMAL"
    resident.is_moving = False
    resident.action_state = ActionState()
    resident.evacuation_readiness = EvacuationReadinessState(
        early_evacuation_tendency=state["early_evacuation_tendency"])
    start = datetime(2018,11,8,6,30)
    for i, obs in zip(range(3,10), state["execution"], strict=True):
        r = plans[i]
        t = start + timedelta(minutes=int(r["minute"]))
        if r["agent_id"] != resident.id or t != datetime.fromisoformat(obs["time"]):
            raise ValueError("Unexpected example key")
        plan = FinalActionPlan(agent_id=resident.id, time_str=obs["time"], hazard_level=r["hazard_level"],
                             primary_goal="", current_goal="", subjective_impression="", world_assessment="",
                             mobility_action=r["physical_action"], reasoning="",
                             tool_info={"evacuation_gate":{"has_order": r["official_signal"]=="order"}})
        held = resident._apply_pre_evacuation_delay_from_plan(plan)
        if held != (obs["status"]=="PREPARING_TO_EVACUATE"):
            raise ValueError(f"Preparation state differs at {t}")
        driving = not held and plan.mobility_action=="EVACUATE_DRIVE"
        if driving != (obs["nav_active"] and obs["travel_mode"]=="drive"):
            raise ValueError(f"Driving status differs at {t}")
    print("S6 verified the 08:00 driving proposal, four preparation steps and 09:00 driving.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--show-prompt", choices=STAGES, help="Write one complete S6 prompt as UTF-8.")
    mode.add_argument("--render-prompt", choices=STAGES, help="Render the template with the supplied fields.")
    parser.add_argument("--fields", type=Path, help="Use a local copy of example_fields.json with --render-prompt.")
    args = parser.parse_args()
    if args.fields and not args.render_prompt:
        parser.error("--fields needs --render-prompt")
    if args.render_prompt:
        source = args.fields or HERE / "example_fields.json"
        data = json.loads(source.read_bytes())
        output = build_prompt(args.render_prompt, data[args.render_prompt])
        sys.stdout.buffer.write(output.encode("utf-8"))
    elif args.show_prompt:
        sys.stdout.buffer.write(prompts()[args.show_prompt].encode("utf-8"))
    else:
        verify()

