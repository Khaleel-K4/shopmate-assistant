# Retrieval score check (step 2.5)

- Embedding model: `intfloat/multilingual-e5-small`
- Threshold under test (`MIN_POLICY_SCORE`): **0.78**
- Covered questions: 11, top score 0.812 to 0.894
- Not covered: 12, top score 0.740 to 0.839
- Covered questions the threshold would drop: **0** (must be 0)
- Uncovered questions the threshold catches alone: **2/12**

The two ranges overlap, so a score threshold alone cannot tell them apart. It is
a coarse filter for clearly unrelated questions; the model's NO_ANSWER and the
no-source guard in agents/customer_agent.py handle the rest.

| Score | Covered? | Top source | Question |
|---|---|---|---|
| 0.894 | yes | shipping.md | Is delivery free? |
| 0.890 | yes | payment.md | Can I pay cash on delivery? |
| 0.885 | yes | cancellation.md | My order was already shipped. Can I still cancel it? |
| 0.885 | yes | payment.md | Is sales tax included in the prices on your website? |
| 0.881 | yes | privacy.md | Do you share my personal data? |
| 0.874 | yes | returns.md | Can I return a phone if it is defective? |
| 0.870 | yes | warranty.md | How long is the warranty on a TV? |
| 0.868 | yes | returns.md | Can I send back earbuds after I opened the box? |
| 0.853 | yes | shipping.md | How many days does delivery to Irbid take? |
| 0.852 | yes | installments.md | What are the conditions for buying in installments? |
| 0.839 | no | shipping.md | Can I pick up my order from a locker? |
| 0.830 | no | returns.md | Can I trade in my old laptop? |
| 0.829 | no | installments.md | Can I pay with Bitcoin? |
| 0.829 | no | branches.md | Do you offer phone repair services? |
| 0.824 | no | branches.md | What is the weather in Amman tomorrow? |
| 0.816 | no | payment.md | Do you have gift cards? |
| 0.815 | no | privacy.md | Do you sell cars? |
| 0.812 | yes | branches.md | What time does the Irbid branch open? |
| 0.809 | no | privacy.md | Do you sell iPhone 17 Pro? |
| 0.807 | no | branches.md | How do I cook mansaf? |
| 0.801 | no | privacy.md | Do you have a loyalty points program? |
| 0.744 | no | privacy.md | What is the capital of France? |
| 0.740 | no | branches.md | Who won the football match yesterday? |
