### Take it to production

Show a diagram and explain each point below. A few short bullets per point are enough; no essay needed.

- What happens when extraction fails, or a new RFQ format appears.
    - gets flagged as a ticket for the engineering team to look into it, and flags the RFQ as a manual RFQ.
- What you would monitor after launch and what would trigger an alert.
    - pipeline health. Flagging an RFQ 2 times. Increased token usage. 
- How reviewer corrections improve the system over time.
    - Corrections will be added to RAG as verified matches for future requests.
- Rough cost and latency per RFQ.
    - Track every LLM request. Log input and output tokens. Latency. Everything on a database with DDL.
- What you would do with two more weeks.
    - Process images, voice notes, build the UI for the whole system, setup CICD, integrations tests, end-to-end testing, setup proper CLAUDE.md, rules, skills, etc.