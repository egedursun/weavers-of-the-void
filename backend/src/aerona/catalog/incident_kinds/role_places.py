import re
from dataclasses import replace
from types import MappingProxyType

from aerona.catalog.incident_kinds.spec import IncidentKindSpec
from aerona.core.total import partial
from aerona.domain.enums.modifier import IncidentRole as R

CROWD_ROLES: MappingProxyType[R, str] = MappingProxyType(
    {
        R.WITNESS: "those who saw it are told by their own accounts, not in the line",
        R.TELLER: "those who passed it on are told by their own accounts, not in the line",
        R.GUEST: "a gathering's guests are counted in its line and each guest's account names their part",
        R.MEMBER: "the members of a body are counted in its line and each member's account names their part",
        R.PLACE: "the place of a happening is told with it in every account",
        R.ORIGIN: "where a happening set out from is told with it in every account",
        R.DESTINATION: "where a happening went is told with it in every account",
    }
)
CONNECTIVES: MappingProxyType[R, str] = partial(
    R,
    {
        R.SUBJECT: ", concerning #",
        R.ACTOR: ", through #",
        R.CO_ACTOR: ", together with #",
        R.TARGET: ", aimed at #",
        R.VICTIM: ", to the harm of #",
        R.BENEFICIARY: ", for #",
        R.OPPONENT: ", against #",
        R.ALLY: ", allied with #",
        R.LEADER: ", led by #",
        R.GIVER: ", given by #",
        R.RECEIVER: ", received by #",
        R.BUYER: ", bought by #",
        R.SELLER: ", sold by #",
        R.LENDER: ", lent by #",
        R.BORROWER: ", borrowed by #",
        R.MAKER: ", made by #",
        R.OWNER: ", held by #",
        R.HEIR: ", with # as heir",
        R.PREDECESSOR: ", after #",
        R.SUCCESSOR: ", followed by #",
        R.ACCUSER: ", on the word of #",
        R.ACCUSED: ", with # accused",
        R.JUDGE: ", before the judge #",
        R.ADVOCATE: ", with # speaking for the accused",
        R.TEACHER: ", taught by #",
        R.LEARNER: ", teaching #",
        R.HEALER: ", tended by #",
        R.PATIENT: ", tending #",
        R.PARENT: ", with # as parent",
        R.CHILD: ", with # as child",
        R.SPOUSE: ", with # as spouse",
        R.OFFICIANT: ", with # officiating",
        R.HOST: ", hosted by #",
        R.ENVOY: ", through the envoy #",
        R.MEDIATOR: ", through the mediation of #",
        R.AUTHORITY: ", under #",
        R.PATRON: ", under the patronage of #",
        R.INSTRUMENT: ", by means of #",
        R.PRODUCT: ", yielding #",
    },
    without=CROWD_ROLES,
)
FIELD = re.compile(r"\{(\w+)")
TOLD_AS_WRITTEN = re.compile(r"\{(\w+)\}\.?")
CLOSING = ".!?"


def named_in(template: str) -> set[str]:
    return set(FIELD.findall(template))


def named_whole(template: str, role: R) -> bool:
    return re.search(r"\{" + role.value + r"(?![\[\w])", template) is not None


def told_as_written(spec: IncidentKindSpec) -> bool:
    found = TOLD_AS_WRITTEN.fullmatch(spec.template.strip())
    return found is not None and found.group(1) not in {declared.role.value for declared in spec.roles}


def missing_roles(spec: IncidentKindSpec) -> list[R]:
    if told_as_written(spec):
        return []
    named = named_in(spec.template)
    return [declared.role for declared in spec.roles if declared.role.value not in named and declared.role not in CROWD_ROLES]


def with_every_role(spec: IncidentKindSpec) -> IncidentKindSpec:
    missing = missing_roles(spec)
    if not missing:
        return spec
    places = "".join(f"{{{role.value}:?{connective}}}" for role in missing if (connective := CONNECTIVES.get(role)) is not None)
    body = spec.template.rstrip()
    remark = remark_at(body)
    if remark is not None:
        return replace(spec, template=f"{body[:remark]}{places}{body[remark:]}")
    if body and body[-1] in CLOSING:
        return replace(spec, template=f"{body[:-1]}{places}{body[-1]}")
    return replace(spec, template=f"{body}{places}")


def remark_at(template: str) -> int | None:
    depth = 0
    found: int | None = None
    for index, letter in enumerate(template):
        if letter == "{":
            depth += 1
        elif letter == "}":
            depth -= 1
        elif letter == ":" and depth == 0 and template[index + 1 : index + 2] == " ":
            found = index
    return found
