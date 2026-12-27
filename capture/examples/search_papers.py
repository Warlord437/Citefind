import citefind

cf = citefind.open(folders=["~/Papers"])

for hit in cf.search("swap the knowledge source without retraining", k=1):
    print(hit.citation)
    print(hit.quote)
