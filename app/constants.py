CITY_CENTRES = {
    "Bengaluru": (12.96801, 77.58710),
    "Chennai":   (13.06893, 80.27467),
    "Delhi":     (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Mumbai":    (19.05897, 72.87822),
    "Pune":      (18.51159, 73.87447),
}

VALID_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

# what users might say -> the dataset's allergen names
ALLERGEN_ALIASES = {
    "peanuts": {"peanut"}, "groundnut": {"peanut"}, "groundnuts": {"peanut"},
    "tree nut": {"tree_nut"}, "tree nuts": {"tree_nut"}, "treenut": {"tree_nut"},
    "nuts": {"peanut", "tree_nut"},            # vague, so block both
    "milk": {"dairy"}, "lactose": {"dairy"}, "cheese": {"dairy"},
    "eggs": {"egg"}, "wheat": {"gluten"},
    "prawn": {"shellfish"}, "prawns": {"shellfish"}, "seafood": {"shellfish"},
    "soya": {"soy"},
}