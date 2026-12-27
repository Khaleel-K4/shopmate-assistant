# Does keyword search improve policy retrieval?

All methods rank the same 56 policy sections. A hit requires the expected file and heading. Either supporting section counts for the OTP and installment refund questions.

| Set | Method | First | Top 4 | Top 4 after E5 ≥ 0.78 | MRR |
|---|---|---:|---:|---:|---:|
| Primary | E5 | 16/25 | 25/25 | 25/25 | 0.800 |
| Primary | Hybrid | 18/25 | 24/25 | 24/25 | 0.823 |
| Primary | Rerank | 18/25 | 25/25 | 25/25 | 0.837 |
| English | E5 | 8/12 | 12/12 | 12/12 | 0.806 |
| English | Hybrid | 8/12 | 11/12 | 11/12 | 0.783 |
| English | Rerank | 8/12 | 12/12 | 12/12 | 0.812 |
| Arabic translated | E5 | 8/13 | 13/13 | 13/13 | 0.795 |
| Arabic translated | Hybrid | 10/13 | 13/13 | 13/13 | 0.859 |
| Arabic translated | Rerank | 10/13 | 13/13 | 13/13 | 0.859 |
| Additional English | E5 | 15/16 | 16/16 | 16/16 | 0.953 |
| Additional English | Hybrid | 14/16 | 14/16 | 14/16 | 0.884 |
| Additional English | Rerank | 14/16 | 16/16 | 16/16 | 0.911 |

MRR averages 1/rank. Higher is better. The last hit column applies the existing cosine cutoff after ranking.
Median additional BM25 and fusion time was 0.086 ms/query (50 repetitions per query, prebuilt index, excluding shared embedding and dense search).

## Method

The primary set uses the policy cases from golden_set.jsonl with frozen English translations from retrieval_eval.md for Arabic. The additional check uses the English side of section_questions.jsonl. These small sets can overlap in topic. They measure retrieval of one supporting section, not answer accuracy, refusal quality or live translation.

E5 uses normalized multilingual-e5-small vectors and exact cosine search. Hybrid combines E5 with BM25 (k1=1.2, b=0.75) by equal-weight reciprocal rank fusion (constant 60). Only keyword matches get lexical credit. No network, agent or database calls are required with cached weights.

Rerank uses hybrid order only within the first 4 E5 results. This exploratory variant was added after observing hybrid misses. By design it preserves the E5 candidate set and cannot recover a section outside it.

## Section ranks by query

| Case | Search text | Target | E5 | Hybrid | Rerank | E5 first | Hybrid first |
|---|---|---|---:|---:|---:|---|---|
| pol-en-01 | If I return something just because I changed my mind, do I have to pay for the courier pickup? | How to start a return | 1 | 1 | 1 | How to start a return | How to start a return |
| pol-en-02 | I paid cash on delivery. How do I get my money back after a return? | Inspection and refunds | 3 | 2 | 2 | How to start a return | Refusing a shipped order |
| pol-en-03 | My phone fell into water. Will the warranty cover the repair? | What the warranty does not cover | 1 | 1 | 1 | What the warranty does not cover | What the warranty does not cover |
| pol-en-04 | How long is the warranty on a PlayStation controller? | Warranty period by product category | 1 | 1 | 1 | Warranty period by product category | Warranty period by product category |
| pol-en-05 | Can you ship my order to my brother in Dubai? | Where we deliver | 1 | 1 | 1 | Where we deliver | Where we deliver |
| pol-en-06 | Can my order be delivered on a Friday? | Delivery times | 2 | 16 | 4 | Delivery fee | When you can cancel an order |
| pol-en-07 | Is there a limit on how much I can pay with cash on delivery? | Cash on delivery | 1 | 3 | 2 | Cash on delivery | Who can pay in installments |
| pol-en-08 | How long do you keep my chats with the support assistant? | How long we keep your data | 3 | 1 | 1 | Customer support | How long we keep your data |
| pol-en-09 | Which branch has the repair centre? | Our branches | 1 | 1 | 1 | Our branches | Our branches |
| pol-en-10 | Can I choose installments and pay cash when the order arrives? | Who can pay in installments | 1 | 2 | 2 | Who can pay in installments | How to pay in installments |
| pol-ar-01 | Can I remove just one item from my order and keep the rest? | Cancelling part of an order | 1 | 1 | 1 | Cancelling part of an order | Cancelling part of an order |
| pol-ar-02 | If I cancel an order paid by credit card, when will the amount be returned to my account? | Refunds for cancelled orders | 2 | 1 | 1 | Returns and cancellations of installment orders | Refunds for cancelled orders |
| pol-ar-03 | Are there any interest fees on the six-month installment plan? | Installment plans and interest | 1 | 1 | 1 | Installment plans and interest | Installment plans and interest |
| pol-ar-04 | What happens if I delay paying an installment? | Paying early or missing an installment | 1 | 1 | 1 | Paying early or missing an installment | Paying early or missing an installment |
| pol-ar-05 | How can I request the deletion of my personal data? | Your rights | 1 | 1 | 1 | Your rights | Your rights |
| pol-ar-06 | Do you have a branch in Aqaba? | Our branches | 1 | 1 | 1 | Our branches | Our branches |
| pol-ar-07 | When does the support team reply to support tickets? | Customer support | 1 | 1 | 1 | Customer support | Customer support |
| pol-ar-08 | Will you ask me for the OTP code here in the chat? | Security warning / The ShopMate support assistant | 1 | 1 | 1 | Security warning | Security warning |
| pol-ar-09 | The delivery agent has arrived and the box is damaged, can I reject the order? | When the courier arrives | 1 | 1 | 1 | When the courier arrives | When the courier arrives |
| pol-ar-10 | Is the battery swelling covered by the warranty? | What the warranty covers | 2 | 3 | 3 | What the warranty does not cover | How to make a warranty claim |
| mix-en-01 | Can I still cancel order 1262? | When you can cancel an order | 2 | 1 | 1 | Cancelling part of an order | When you can cancel an order |
| mix-en-02 | Order 1254 hasn't arrived yet. Can I change the delivery address? | Changing the delivery address | 1 | 1 | 1 | Changing the delivery address | Changing the delivery address |
| mix-ar-01 | Can I cancel order 1271? | When you can cancel an order | 2 | 2 | 2 | Cancelling part of an order | Cancelling part of an order |
| mix-ar-02 | How will I be refunded if I return order number 1233? | Inspection and refunds / Returns and cancellations of installment orders | 3 | 3 | 3 | How to start a return | How to start a return |
| tkt-ar-01 | The Pixel phone I bought in order 1160 keeps turning off by itself, I am fed up with it | What the warranty covers | 2 | 1 | 1 | What the warranty does not cover | What the warranty covers |
| extra-01 | When do the stores close on Fridays? | Opening hours | 1 | 14 | 3 | Opening hours | Delivery times |
| extra-02 | How soon should I expect a reply to my support email? | Customer support | 1 | 1 | 1 | Customer support | Customer support |
| extra-03 | What happens to my card payment if I refuse the parcel at the door? | Refusing a shipped order | 1 | 1 | 1 | Refusing a shipped order | Refusing a shipped order |
| extra-04 | Can the store cancel my purchase because the listed price was wrong? | When ShopMate cancels an order | 1 | 1 | 1 | When ShopMate cancels an order | When ShopMate cancels an order |
| extra-05 | Is there a minimum purchase amount for monthly payments? | Who can pay in installments | 4 | 15 | 4 | How to pay in installments | How to pay in installments |
| extra-06 | Does the bank charge extra for a twelve-month plan? | Installment plans and interest | 1 | 1 | 1 | Installment plans and interest | Installment plans and interest |
| extra-07 | My card payment failed but the bank put a hold on the money. Will it be released? | Card payments | 1 | 1 | 1 | Card payments | Card payments |
| extra-08 | When will I receive an electronic invoice for my purchase? | Invoices | 1 | 1 | 1 | Invoices | Invoices |
| extra-09 | Which of my details does the courier receive? | Who we share data with | 1 | 1 | 1 | Who we share data with | Who we share data with |
| extra-10 | How long do you retain a closed support ticket? | How long we keep your data | 1 | 1 | 1 | How long we keep your data | How long we keep your data |
| extra-11 | Can I swap my purchase for the same model in another colour at a branch? | Exchanges | 1 | 1 | 1 | Exchanges | Exchanges |
| extra-12 | Can I send back a working memory card after opening the packaging? | Products that cannot be returned | 1 | 1 | 1 | Products that cannot be returned | Products that cannot be returned |
| extra-13 | Will the delivery team mount my new television on the wall? | Large products | 1 | 1 | 1 | Large products | Large products |
| extra-14 | Can I collect an online purchase from a store instead of waiting for delivery? | Branch pickup | 1 | 1 | 1 | Branch pickup | Branch pickup |
| extra-15 | Should I back up my photos before sending my phone for repair? | Your data | 1 | 1 | 1 | Your data | Your data |
| extra-16 | How many months of warranty do I get with a gaming keyboard? | Warranty period by product category | 1 | 1 | 1 | Warranty period by product category | Warranty period by product category |
