# Evaluation report

Run: 2026-11-28 19:09 · model: retrieval only · top-k: 5

| Metric | Score |
| --- | --- |
| Questions | 74 scored (59 answerable, 15 should refuse) |
| Retrieval hit@5 | 88% (52/59) |
| Retrieval MRR | 0.80 |
| Answer passage found@5 | 71% (35/49) |

## Failures

- **rent-01** How much can my landlord ask for a deposit? - right page, but not the passage with the answer
- **res-01** Where do I apply for a residence permit for studying in Berlin? - right page, but not the passage with the answer
- **anm-07** What happens if I miss the 14-day deadline because there are no Bürgeramt appointments available? - right page, but not the passage with the answer
- **anm-11** Can someone else go to the Bürgeramt to register my address for me if I have a lecture? - right page, but not the passage with the answer
- **anm-12** Do I need to deregister (Abmeldung) when I finish my exchange semester and leave Germany? - expected source not retrieved
- **anm-14** Is the rental contract (Mietvertrag) enough to register my address if my landlord refuses to fill out the Wohnungsgeberbestätigung? - right page, but not the passage with the answer
- **rent-03** Can my landlord demand the entire security deposit in one lump sum before I even get the keys? - expected source not retrieved
- **rent-07** What is a Schufa credit check and how am I supposed to have one if I just arrived in Germany? - expected source not retrieved
- **rent-08** Can I sublet my dorm room or apartment while I go home for the summer break? - right page, but not the passage with the answer
- **rent-09** How soon after moving out does my landlord have to give back my Kaution? - right page, but not the passage with the answer
- **rent-11** What is a Mietpreisbremse and does it apply to furnished student rooms in Berlin? - expected source not retrieved
- **rent-12** What is a Wohnungsübergabeprotokoll and why should I fill one out on move-in day? - right page, but not the passage with the answer
- **bank-06** Can a German bank refuse to open a Basiskonto for me because I do not have an Anmeldung yet? - right page, but not the passage with the answer
- **bank-08** What is the difference between a Girocard (EC-Karte) and a debit Visa or Mastercard in Germany? - expected source not retrieved
- **bank-09** Are there alternatives to a Sperrkonto to prove financial means for my student visa? - right page, but not the passage with the answer
- **health-06** I am doing a preparatory language course (Studienkolleg) before my degree. Can I get the cheap public student rate? - right page, but not the passage with the answer
- **res-03** My national entry visa expires in two weeks, and my LEA appointment isn't for three months. Will I be here illegally? - expected source not retrieved
- **res-10** Do I need to show proof of German language skills if my Master's program in Berlin is taught 100% in English? - expected source not retrieved
