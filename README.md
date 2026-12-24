# Charity Checker

Laat in Home Assistant zien welke collectes en fondsenwervers deze week bij je kunnen aanbellen.

![Twee badges op een dashboard: Werving met Cordaid en Collecte met Rode Kruis](https://raw.githubusercontent.com/nuthand/charity_checker/HEAD/images/dashboard.png)

Belangrijkste toepassingen:

1. Weten of je al geld klaar kunt leggen voor de vriendelijke collecterende buren, of
2. Uitzoeken of er een verkooppraatje van een fondsenwerver aan zit te komen.
3. Illegale collecteurs herkennen.

De fondsenwervers zijn er enkel op uit om je gegevens te verzamelen en je voor een herhalende betaling aan te melden (gegevens achterlaten, inschrijven op een tablet etc.). Een groot deel van de verzamelde donaties gaat daar naar hun kosten.

Daarnaast helpt dit je om verkopers te herkennen die misbruik maken van het goede doel. Zo zijn er regelmatig illegale collecteurs actief die spullen verkopen. Ook voor zulke verkoop is meestal een vergunning nodig.

> Dit is een onofficieel project. Het is niet verbonden aan of goedgekeurd door het CBF. De gegevens komen van de website van het CBF.

## Sensoren

| Sensor | Wat | Bron |
|---|---|---|
| `sensor.charity_checker_1234ab_werving` | Wie er donateurs werft in je buurt (vaak met een tablet / direct&nbsp;inschrijven) | [Wervingsrooster](https://wervingsrooster.cbf.nl/) |
| `sensor.charity_checker_1234ab_collecte` | Wie er collecteert in je gemeente | [Collecterooster](https://cbf.nl/collecterooster) |

De waarde is:

- **de naam** van het goede doel; meerdere namen staan met ` | ` ertussen
- **`-`** als er niemand bekend is
- **vrij periode** (alleen bij Collecte) in een week zonder landelijke collecte, die vrij is voor lokale collectes
- **niet beschikbaar** als de website van het CBF niet bereikbaar of veranderd is

Het attribuut `status` is `reserved`, `none_known` of `free_period` (vrij periode). Het attribuut `items` is een lijst met namen.

## Installeren

1. Ga naar **Instellingen > Marketplace**, kies de optie om een repository via een link toe te voegen (**Add from link**) en vul `https://github.com/nuthand/charity_checker` in. Home Assistant vraagt je hiervoor eenmalig om in te loggen bij GitHub.
2. Installeer **Charity Checker** en herstart Home Assistant.
3. Ga naar **Instellingen > Apparaten & diensten > Integratie toevoegen** en kies **Charity Checker**.
4. Vul je postcode in en kies je gemeente.

De Marketplace zit in Home Assistant vanaf versie 2026.11. Gebruik je een oudere versie (minimaal 2026.3), voeg de link dan in HACS toe als aangepaste repository van het type **Integratie**.

## Op je dashboard

Vanaf Home Assistant 2026.11 staat de naam van het apparaat voor de naam van de sensor, bijvoorbeeld "Charity Checker 1234AB Werving". Wil je een kortere naam, of je postcode niet op je dashboard? Geef de badge of kaart dan zelf een naam, zoals "Werving".

## Vernieuwen

De gegevens worden om 08:00, 12:00 en 16:00 vernieuwd. Met het tandwiel kies je een ander tijdstip voor de eerste keer; daarna volgt elke 4 uur een vernieuwing, tot ongeveer 18:00. Om de website van het CBF te ontlasten, heeft elke installatie een eigen vaste vertraging van maximaal 30 minuten: 08:00 wordt bijvoorbeeld altijd 08:17. Na een fout probeert de integratie het elke 30 minuten opnieuw, maximaal 6 keer.

## Problemen

Verandert het CBF zijn website, of herkent het CBF je gemeente niet meer, dan verschijnt na 2 dagen een melding onder **Instellingen > Reparaties**. Kijk dan of er een update is, of maak een [issue](https://github.com/nuthand/charity_checker/issues) aan.

Voeg aan een issue het bestand met diagnostische gegevens toe: **Instellingen > Apparaten & diensten > Charity Checker > ⋮ > Diagnostische gegevens downloaden**. Begrijpt de integratie een pagina van het CBF niet, dan staat in dat bestand ook het stuk dat niet gelezen kon worden. Je postcode, buurtcode en gemeente worden daarin vervangen door `***`. De namen van de goede doelen staan er wel in.

Toont een sensor een verkeerde naam? Noem dan ook je gemeente (Collecte) of je buurtcode (Werving). Je buurtcode vind je door in je browser `https://wervingsrooster.cbf.nl/Home/SearchMuncipality?query=1234AB` te openen met je eigen postcode; de code staat achter `QUARTER_CODE`.

## Voorbeeld

Een melding als er een nieuw goed doel in je buurt werft:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.charity_checker_1234ab_werving
    not_to: ["-", "unavailable", "unknown"]
    not_from: ["unavailable", "unknown"]
conditions:
  - condition: template
    value_template: "{{ trigger.from_state is not none and trigger.from_state.state != trigger.to_state.state }}"
actions:
  - action: notify.notify
    data:
      message: "Deze week aan de deur: {{ trigger.to_state.state }}"
```

## Privacy

Je postcode, buurtcode en gemeente gaan alleen naar de website van het CBF.

Een aangemeld [issue](https://github.com/nuthand/charity_checker/issues) is openbaar. Let daarom op wat je deelt:

- **Diagnostische gegevens:** hierin worden je postcode, buurtcode en gemeente weggelaten of vervangen door `***`. Kijk het bestand voor de zekerheid even na: de naam van je buurt kan er nog in staan als het CBF die op een onverwachte plek zet. Home Assistant voegt zelf ook je versie en een lijst van je andere aangepaste integraties toe.
- **Logboeken:** hierin kunnen je postcode (ook in de namen van de sensoren) en je buurtcode staan. Haal je postcode weg voordat je een logboek deelt. De buurtcode kun je laten staan: die geldt voor een hele buurt, niet voor je adres.

## Licentie

[MIT](LICENSE)
