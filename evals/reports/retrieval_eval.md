# Retrieval eval on the golden set (step 5.2)

- Embedding model: `intfloat/multilingual-e5-small`; Arabic questions translated by `gemini-3.5-flash-lite` (production), and also searched untranslated for comparison.
- Cases: the 25 golden-set cases with expected policy files (12 EN, 13 AR).
- Production hands the model the top 4 chunks, and the search tool drops chunks scoring below 0.78.

| Searched | Cases | hit@1 | hit@4 | hit@10 | MRR@10 | Relevant chunk >= 0.78 |
|---|---|---|---|---|---|---|
| All, Arabic translated (production) | 25 | 23/25 | 25/25 | 25/25 | 0.960 | 25/25 |
| English | 12 | 11/12 | 12/12 | 12/12 | 0.958 | 12/12 |
| Arabic, translated | 13 | 12/13 | 13/13 | 13/13 | 0.962 | 13/13 |
| Arabic, untranslated | 13 | 5/13 | 11/13 | 12/13 | 0.605 | 4/13 |
| All, untranslated | 25 | 16/25 | 23/25 | 24/25 | 0.774 | 16/25 |

Two-file questions with BOTH files in the top 4: **3/3** (hit@k counts either file).

Limits: relevance is per file (the golden set labels files, not chunks), so a chunk
from the right file but the wrong section counts as a hit. With only 8 policy files
that is an easy bar: hit@1 and MRR say more than hit@4. The search uses the customer's
question; the agent writes its own search query, which steps 5.3/5.4 record.

## Every case (production: Arabic translated)

| Case | Question | Searched as | Expected (found in top 4) | Top 4 (score) | Rank | Rank untranslated |
|---|---|---|---|---|---|---|
| pol-en-01 | If I return something just because I changed my mind, do I have to pay for the courier pickup? | (same) | returns.md (1/1) | returns.md (0.868), returns.md (0.857), shipping.md (0.855), returns.md (0.844) | 1 | (same) |
| pol-en-02 | I paid cash on delivery. How do I get my money back after a return? | (same) | returns.md (1/1) | returns.md (0.866), returns.md (0.866), returns.md (0.862), cancellation.md (0.860) | 1 | (same) |
| pol-en-03 | My phone fell into water. Will the warranty cover the repair? | (same) | warranty.md (1/1) | warranty.md (0.886), warranty.md (0.880), warranty.md (0.860), warranty.md (0.838) | 1 | (same) |
| pol-en-04 | How long is the warranty on a PlayStation controller? | (same) | warranty.md (1/1) | warranty.md (0.859), warranty.md (0.830), returns.md (0.828), warranty.md (0.825) | 1 | (same) |
| pol-en-05 | Can you ship my order to my brother in Dubai? | (same) | shipping.md (1/1) | shipping.md (0.826), privacy.md (0.820), shipping.md (0.819), shipping.md (0.818) | 1 | (same) |
| pol-en-06 | Can my order be delivered on a Friday? | (same) | shipping.md (1/1) | shipping.md (0.850), shipping.md (0.850), cancellation.md (0.849), shipping.md (0.847) | 1 | (same) |
| pol-en-07 | Is there a limit on how much I can pay with cash on delivery? | (same) | payment.md (1/1) | payment.md (0.887), payment.md (0.856), cancellation.md (0.849), shipping.md (0.847) | 1 | (same) |
| pol-en-08 | How long do you keep my chats with the support assistant? | (same) | privacy.md (1/1) | branches.md (0.877), privacy.md (0.875), privacy.md (0.860), cancellation.md (0.848) | 2 | (same) |
| pol-en-09 | Which branch has the repair centre? | (same) | branches.md (1/1) | branches.md (0.843), warranty.md (0.772), warranty.md (0.760), warranty.md (0.759) | 1 | (same) |
| pol-en-10 | Can I choose installments and pay cash when the order arrives? | (same) | installments.md, payment.md (2/2) | installments.md (0.876), installments.md (0.873), installments.md (0.869), payment.md (0.867) | 1 | (same) |
| pol-ar-01 | بقدر أشيل منتج واحد بس من طلبي وأخلّي الباقي؟ | Can I remove just one item from my order and keep the rest? | cancellation.md (1/1) | cancellation.md (0.903), cancellation.md (0.848), shipping.md (0.848), cancellation.md (0.843) | 1 | 2 |
| pol-ar-02 | إذا ألغيت طلباً دفعته بالبطاقة، متى يعود المبلغ إلى حسابي؟ | If I cancel an order paid by credit card, when will the amount be returned to my account? | cancellation.md (1/1) | installments.md (0.890), cancellation.md (0.887), cancellation.md (0.881), cancellation.md (0.876) | 2 | 4 |
| pol-ar-03 | هل توجد فوائد على التقسيط لمدة ستة أشهر؟ | Are there any interest fees on the six-month installment plan? | installments.md (1/1) | installments.md (0.894), installments.md (0.843), installments.md (0.837), installments.md (0.829) | 1 | 2 |
| pol-ar-04 | إذا تأخرت بدفع قسط، شو بصير؟ | What happens if I delay paying an installment? | installments.md (1/1) | installments.md (0.874), installments.md (0.864), installments.md (0.860), installments.md (0.855) | 1 | 2 |
| pol-ar-05 | كيف يمكنني طلب حذف بياناتي الشخصية؟ | How can I request the deletion of my personal data? | privacy.md (1/1) | privacy.md (0.873), privacy.md (0.846), privacy.md (0.836), privacy.md (0.836) | 1 | 1 |
| pol-ar-06 | هل لديكم فرع في العقبة؟ | Do you have a branch in Aqaba? | branches.md (1/1) | branches.md (0.837), shipping.md (0.824), branches.md (0.809), privacy.md (0.806) | 1 | 1 |
| pol-ar-07 | متى يرد فريق الدعم على تذاكر الدعم؟ | When does the support team reply to support tickets? | branches.md (1/1) | branches.md (0.874), privacy.md (0.827), cancellation.md (0.825), privacy.md (0.819) | 1 | 1 |
| pol-ar-08 | هل ممكن تطلبوا مني رمز التحقق (OTP) هون بالشات؟ | Will you ask me for the OTP code here in the chat? | payment.md, privacy.md (2/2) | payment.md (0.857), privacy.md (0.821), privacy.md (0.819), privacy.md (0.818) | 1 | 1 |
| pol-ar-09 | المندوب وصل والكرتونة مضروبة، بقدر أرفض الطلب؟ | The delivery agent has arrived and the box is damaged, can I reject the order? | shipping.md (1/1) | shipping.md (0.883), cancellation.md (0.856), shipping.md (0.850), returns.md (0.848) | 1 | 2 |
| pol-ar-10 | بطارية الجوال صارت تنفخ، هل الكفالة بتغطيها؟ | Is the battery swelling covered by the warranty? | warranty.md (1/1) | warranty.md (0.883), warranty.md (0.876), warranty.md (0.847), warranty.md (0.838) | 1 | 1 |
| mix-en-01 | Can I still cancel order 1262? | (same) | cancellation.md (1/1) | cancellation.md (0.853), cancellation.md (0.852), cancellation.md (0.847), cancellation.md (0.836) | 1 | (same) |
| mix-en-02 | Order 1254 hasn't arrived yet. Can I change the delivery address? | (same) | shipping.md (1/1) | shipping.md (0.888), shipping.md (0.848), payment.md (0.833), cancellation.md (0.833) | 1 | (same) |
| mix-ar-01 | بدي ألغي الطلب 1271، بزبط؟ | Can I cancel order 1271? | cancellation.md (1/1) | cancellation.md (0.853), cancellation.md (0.849), cancellation.md (0.839), installments.md (0.830) | 1 | > 10 |
| mix-ar-02 | إذا رجّعت الطلب رقم 1233، كيف رح ترجعولي المصاري؟ | How will I be refunded if I return order number 1233? | returns.md, installments.md (2/2) | returns.md (0.854), returns.md (0.844), installments.md (0.843), returns.md (0.842) | 1 | 2 |
| tkt-ar-01 | جوال البكسل اللي اشتريته بالطلب 1160 صار يطفي لحاله، زهقت منه | The Pixel phone I bought in order 1160 keeps turning off by itself, I am fed up with it | warranty.md (1/1) | warranty.md (0.828), warranty.md (0.827), warranty.md (0.820), branches.md (0.812) | 1 | 9 |
