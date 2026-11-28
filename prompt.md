You are principal AI Engineer tasked with creating POC for a RFQ processor.
The principles for this build are:
- Adaptar based for scalability and flexibility. We will have different incoming file formats in the future and we need to be able to adapt quickly.
- Registry. The incoming trigger will identify the type of file and load the right adapter from the registry.
- Adapters for the databases. For this POC, we will use a csv adapter on /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/cross_reference.csv, /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/products.csv, and /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/customers.csv.
- All used models will be declared in a global config.yaml, so changing a model version is a config change and not a code change
- For this POC we won't be used Bedrock and any token-based service, we will be leveraging a claude plan OAth token and use `claude -p` (not sure if that's the right command) so we don't have to pay for token and just use the plan's tokens. In production we will use API pased models. This means, the model calls should be an adapter so we can easily switch providers and methods in the future.
- For simplicity, everything will be handled in memory for this POC, in production we will have checkpointing in between stages for idempotency.
- we will have a cli.py that hosts all the entrypoints described below.

0- setup_vsi.py: For this POC, this entrypoint will setup a vector search index using an opensource option that can live in our file directory. It will process and embed /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/products.csv. The fields to embed are "Description - Category" as a single sentence. No chunking for this POC as all are short sentences. The ID is the part number
1 - trigger.py: For this POC it's going to be stubbed with the files in /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/rfqs. In production it will be some kind of webhook or sftp server for processing emails. So the incoming tigger should be an adatper. The output of this entrypoint will be the loaded raw text from the incoming request/trigger.
2 - extract.py: It will take the raw text and pass it off to an LLM (Claude Opus 5.5) to normalize the data into a preditermined schema. The output of this entrypoint will be a dict/json. 
3- validate.py: Use pydantic to validate the schema output and that no critical value is missing. If there is a missing critical value, it shoud be raised for human review. For this POC, the human review will just be a write to a review/ folder. In prod, we will have a UI and flag it. Once a human review is done, the file is sent back to this entrypoint. We need to keep track of how many times a file gets flagged, after 2 times, it can't be sent back. It will need to be handled manually in its entirety. The output of this entrypoint will be the schema as dict/json.
4 - search.py: We will run a programmatic match on /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/cross_reference.csv if the previous stage was able to extract a part number. The part number should be checked against Ridgeline's part number and the competitor part number. The output should be ridgeline's part number so it can be queried in /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/products.csv for price and all the necessary fields. If there is no part number, the line item should be sent to the fallback search method.
5 - rag.py: This entrypoint will perform rag + hybrid search + reraking on a vector search index against the description returned by the validate.py entrypoint. This stage only runs if search.py doesn't return a match. What we care about here is getting the right part number back so we can map it in the /Users/ronaldpacheco/Desktop/fullstack-challenge/ridgeline-quote-desk/data/products.csv the same way search.py does it.
6- pre_review.py: This entrypoint will take the parts retruned by the previous stage and validate them against the raw RFQ text. This LLM will return a pass/fail response on each item plus a short description of what failed if failed. If failed, raise for human review including the short desctiption.
7 - build_quote.py: This entrypoint runs when pre_review.py passes, uses an LLM to write a quote on a preditermined template quote. 
8- hold_review.py: takes the output of the previous stage and puts it in outputs/<rfq file name without extension>.json
output file format:
```{
  "rfq_id": "rfq_00_example",
  "customer_id": "C1000",
  "lines": [
    {
      "line": 1,
      "as_written": "12 ea widget bearings",
      "quantity": 12,
      "unit": "EA",
      "ridgeline_part_number": "RL000000",
      "match_method": "description",
      "confidence": 0.91,
      "needs_review": false,
      "flags": []
    }
  ]
}```



