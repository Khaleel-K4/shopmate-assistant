# Does including policy headings improve retrieval?

Each of the 16 policy questions has an English and a Modern Standard Arabic version. Both search the same 56 English passages with `intfloat/multilingual-e5-small`.
A hit requires the expected file and heading. Lower ranks are better.

This small offline comparison isolates the heading prefix. It skips translation, agent rewriting and the score filter, so it measures raw ranking only.

| Query | Passage | Hit@1 | Hit@4 |
|---|---|---:|---:|
| English | Body only | 13/16 | 16/16 |
| English | Title + heading + body | 15/16 | 16/16 |
| Arabic | Body only | 11/16 | 14/16 |
| Arabic | Title + heading + body | 10/16 | 13/16 |

## Rank of the expected section

| Question | Target | Body only | With headings |
|---|---|---:|---:|
| When do the stores close on Fridays? | branches.md / Opening hours | 1 | 1 |
| How soon should I expect a reply to my support email? | branches.md / Customer support | 1 | 1 |
| What happens to my card payment if I refuse the parcel at the door? | cancellation.md / Refusing a shipped order | 1 | 1 |
| Can the store cancel my purchase because the listed price was wrong? | cancellation.md / When ShopMate cancels an order | 1 | 1 |
| Is there a minimum purchase amount for monthly payments? | installments.md / Who can pay in installments | 4 | 4 |
| Does the bank charge extra for a twelve-month plan? | installments.md / Installment plans and interest | 1 | 1 |
| My card payment failed but the bank put a hold on the money. Will it be released? | payment.md / Card payments | 1 | 1 |
| When will I receive an electronic invoice for my purchase? | payment.md / Invoices | 1 | 1 |
| Which of my details does the courier receive? | privacy.md / Who we share data with | 3 | 1 |
| How long do you retain a closed support ticket? | privacy.md / How long we keep your data | 1 | 1 |
| Can I swap my purchase for the same model in another colour at a branch? | returns.md / Exchanges | 1 | 1 |
| Can I send back a working memory card after opening the packaging? | returns.md / Products that cannot be returned | 1 | 1 |
| Will the delivery team mount my new television on the wall? | shipping.md / Large products | 1 | 1 |
| Can I collect an online purchase from a store instead of waiting for delivery? | shipping.md / Branch pickup | 2 | 1 |
| Should I back up my photos before sending my phone for repair? | warranty.md / Your data | 1 | 1 |
| How many months of warranty do I get with a gaming keyboard? | warranty.md / Warranty period by product category | 1 | 1 |
| متى تغلق الفروع يوم الجمعة؟ | branches.md / Opening hours | 1 | 1 |
| متى أتوقع الرد على رسالتي إلى بريد الدعم؟ | branches.md / Customer support | 1 | 1 |
| ماذا يحدث للمبلغ الذي دفعته بالبطاقة إذا رفضت استلام الطرد عند وصوله؟ | cancellation.md / Refusing a shipped order | 1 | 1 |
| هل يحق للمتجر إلغاء طلبي إذا كان السعر المعروض خاطئًا؟ | cancellation.md / When ShopMate cancels an order | 3 | 8 |
| هل يوجد حد أدنى لقيمة المشتريات عند الدفع بالتقسيط؟ | installments.md / Who can pay in installments | 3 | 3 |
| هل يفرض البنك رسومًا إضافية على خطة التقسيط لمدة عام؟ | installments.md / Installment plans and interest | 2 | 1 |
| فشلت عملية الدفع بالبطاقة لكن البنك حجز المبلغ. هل سيُرفع الحجز؟ | payment.md / Card payments | 10 | 6 |
| متى سأحصل على الفاتورة الإلكترونية لمشترياتي؟ | payment.md / Invoices | 1 | 2 |
| ما البيانات التي يحصل عليها مندوب التوصيل عني؟ | privacy.md / Who we share data with | 1 | 1 |
| كم تحتفظون بتذكرة الدعم بعد إغلاقها؟ | privacy.md / How long we keep your data | 1 | 1 |
| هل يمكنني استبدال المنتج في أحد الفروع بآخر من الطراز نفسه بلون مختلف؟ | returns.md / Exchanges | 1 | 1 |
| هل يمكنني إرجاع بطاقة ذاكرة سليمة بعد فتح عبوتها؟ | returns.md / Products that cannot be returned | 1 | 1 |
| هل سيُثبّت فريق التوصيل التلفاز الجديد على الحائط؟ | shipping.md / Large products | 1 | 3 |
| هل يمكنني استلام طلبي الإلكتروني من المتجر بدلًا من انتظار التوصيل؟ | shipping.md / Branch pickup | 14 | 11 |
| هل ينبغي أن أنسخ صوري احتياطيًا قبل إرسال هاتفي للإصلاح؟ | warranty.md / Your data | 1 | 1 |
| كم شهرًا يستمر ضمان لوحة مفاتيح الألعاب؟ | warranty.md / Warranty period by product category | 1 | 1 |
