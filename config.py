"""Everything Jake might want changed lives here."""
ZIPS = ["19102", "19103", "19104", "19106", "19107", "19118",
        "19123", "19125", "19127", "19130", "19146", "19147"]

# Zoning codes the scorer has a real unit rule for. OPA writes RM-1 as RM1, so no dashes here.
# These must stay in step with ZONE_RULES in web/score.js: a code listed here but missing there
# loads fine and then shows no unit count and no bid, which is safe but wastes a row.
#   Set ZONING = None to pull every vacant lot whatever its zoning. Useful for seeing the whole
#   inventory, but anything without a unit rule gets no bid ladder and is capped at a score of 15.
#   Run `python -m pipeline.scope --zones` first to see which unmodeled codes actually have volume.
# Some zips have almost no RM-1, so these codes are pulled there as well. Each has a unit rule in
# web/score.js (ZONE_RULES); CMX-3/4/5 unit counts are estimates from floor area, not by-right counts.
ZONING_BY_ZIP = {
    "19102": ["CMX4", "CMX5"],
    "19103": ["CMX3", "CMX4", "CMX5", "RSA5"],
    "19106": ["CMX3", "CMX4", "CMX5", "RSA5"],
    "19118": ["RSD1", "RSD2", "RSD3", "RSA1", "RSA2", "RSA3"],
}
ZONING = ["RM1"]      # Jake buys RM-1. Add "RM2" here to include it; None pulls every zoning code.
# The zoning codes that have a unit rule, kept here for reference. Put this list back in place of
# None to narrow the pull again:
#   ["RM1", "RM2", "RSA1", "RSA2", "RSA3", "RSA4", "RSA5", "RSD1", "RSD2", "RSD3", "RTA1"]
LAND_CATEGORY_CODES = ["6", "12", "13"]  # vacant land, vacant land residential / non-residential
CARTO = "https://phl.carto.com/api/v2/sql"
ARCGIS = "https://services.arcgis.com/fLeGjb7u4uXqeF9q/arcgis/rest/services"
PAGE = 10000        # rows per Carto page
CHUNK = 250         # OPA numbers per IN (...) query
USER_AGENT = "jake-effective-land/0.1 (personal research tool)"
EXCLUDE_DESCRIPTIONS = ["CONDO PARKING SPACE"]   # coded as vacant land by OPA but not buildable lots
