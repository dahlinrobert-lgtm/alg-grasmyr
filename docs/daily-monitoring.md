# Daglig operativ bevakning av Älgdata

## Syfte

Den dagliga processen ska skapa en daterad mätpunkt för varje uttryckligen aktiverat jaktområde. Den är inte en historisk inventering. Historisk inventering körs separat via den manuella workflowen `historical-algdata-inventory.yml`.

## Områdesregister

`config/daily_monitored_areas.json` är den auktoritativa allowlisten för dagliga körningar.

- `active`: kör daglig rapport för området.
- `historical_only`: behåll historisk identitet och proveniens men gör ingen daglig portalfråga.
- `inactive`: tillfälligt avstängt område; gör ingen daglig portalfråga.

Varje `area_key` är en beständig intern nyckel för lagringskatalogen. Portal-ID och officiellt visnings-ID är källidentifikatorer, inte garanterade permanenta geografiska identiteter. Områdesbyten eller ändrade portal-ID ska dokumenteras som nya observationer/tidsintervall; äldre snapshots ska inte flyttas, skrivas över eller slås ihop.

## Aktuell konfiguration

| Område | Status | Portal-ID | Motivering |
|---|---|---:|---|
| Hörneåns älgskötselområde | `active` | `724577` | Valet och en icke-tom rapport verifierades i snapshot 2026-12-05 |
| Gräsmyrs viltvårdsområde | `historical_only` | `718148` | Historiska rader 2010/2011–2012/2013; ID saknades i senare aktuell områdesväljare |

Gräsmyrs frånvaro i senare urval betyder inte noll avskjutning. Det får inte aktiveras igen förrän en ny portalidentitet och rapporttäckning har verifierats.

## Körbeteende och felhantering

`scripts/run_daily_snapshots.py` validerar registret och kör varje aktivt område separat via `scripts/daily_statistics_snapshot.py`.

- Varje aktivt område får sin egen katalog och jämförelsehistorik.
- Ett misslyckat område hindrar inte att övriga aktiva områden försöks.
- Om minst ett aktivt område misslyckas blir hela workflowen röd efter att övriga områden har körts.
- Historiska/inaktiva poster hoppas över uttryckligen; de räknas inte som lyckade datainsamlingar.
- En aktiv post utan nödvändiga identifierare eller säsongsfilter stoppar körningen innan hämtning.
- Snapshotfiler är create-only. Befintliga daterade filer skrivs aldrig över med nytt innehåll.
- Saknad rapport, tom rapport, saknat område eller ofullständig körning får aldrig omvandlas till nollvärden eller borttagningar.

## Säsongsintervall

Hörneåns dagliga rapport omfattar för närvarande 2020/2021–2026/2027. Det ger aktuell säsong plus möjlighet att upptäcka sena rapporteringar och rättelser i närliggande säsonger. Intervallet ändras först när portalens rapporteringsbeteende och uppföljningsbehov har verifierats.

## Aktivering av nya områden

Före `status: active` krävs:
1. Officiellt visnings-ID och portalens interna ID observerade i aktuell väljare.
2. Län, ÄFO och gränsläge verifierade.
3. En faktisk rapportkörning med förväntat område valt och minst en datarad.
4. Rapportens säsongstäckning och CSV-struktur validerade.
5. Beslut om säsongsintervall och beständig `area_key` dokumenterat.

En historisk identitet får inte aktiveras bara för att ett äldre portal-ID finns i arkivet.
