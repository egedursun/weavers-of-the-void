from types import MappingProxyType

REPEATED_KINDS: MappingProxyType[str, str] = MappingProxyType(
    {
        "body.asphyxiated": "one body can lose its breath more than once in a year, each time told alike",
        "body.injured": "one body can take the same wound more than once in a year",
        "injury.destroyed": "one body can lose two parts of the same name, as two hands",
        "social.taboo_word": "the same misplaced word can give the same offence twice in a year",
        "sky.aurora_spread": "a world's sky can light up with the same reach several times a year",
        "sky.outage": "the same networks of a world can fail more than once in a year",
        "sky.transit": "the same body can cross the same sun more than once in a year",
        "trade_route.shipwreck": "two ships of one route can be lost alike in one year",
        "land.fossil_traded": "the same bed can yield remains for trade more than once a year",
        "demography.displaced": "the same number of folk can be driven out of one place twice in a year",
        "disasters.earthquake": "the same land can shake with the same strength twice in a year",
        "deep.passage_collapsed": "two passages of the same name can fall in the same year",
    }
)
