# Uber receipts: set-up guide

Uber sends a receipt email to your work address for every trip and Uber Eats order on your
**Uber for Business** profile. Igloo Expense Manager turns those emails into PDF receipts, keeps the
business ones, skips personal trips, and picks **Uber Business Account** as the card used.

How the emails reach the app depends on your Outlook:

| You use | Set-up |
|---|---|
| Outlook on the web, or the new Outlook app | Power Automate flow (below), once |
| Classic Outlook for Windows | Nothing. Tools › Uber receipts › tick "Also check classic Outlook on this PC" |
| Either, for older emails | Download the email (… › Download / Save as) and drag the file onto the app |

## Power Automate flow (about 10 minutes, once)

Power Automate comes with Office 365. The flow saves a copy of every Uber email into your Dropbox.
It doesn't forward anything and needs no admin rights.

1. Open **https://make.powerautomate.com** and sign in with your Igloo account.
2. Click **+ Create** on the left, then **Automated cloud flow**.
3. Name it `Uber receipts to Dropbox`. In "Choose your flow's trigger", search for **When a new email arrives (V3)**
   (Office 365 Outlook), select it, and click **Create**.
4. Click the trigger box. Set **Folder** to **Inbox**. Leave **From** empty. Set **Include Attachments** to **No**.
5. Click **+** under the trigger, **Add an action**, search **Condition**, and add it.
   - Left box: click the lightning icon and pick **From** (from "When a new email arrives").
   - Middle: **contains**.
   - Right box: type `uber.com`.
6. In the **True** branch click **+**, **Add an action**, search **Export email (V2)** (Office 365 Outlook).
   Set **Message Id** to **Message Id** from the trigger (lightning icon).
7. Under it click **+**, **Add an action**, search **Dropbox**, choose **Create file**.
   Sign in to Dropbox when asked and click **Allow**. Then:
   - **Folder Path**: `/Uber receipts`
   - **File Name**: click the **fx** icon and paste
     `concat('Uber ', formatDateTime(utcNow(), 'yyyy-MM-dd HHmmss'), ' ', guid(), '.eml')`, then **Add**.
   - **File Content**: lightning icon, then **Body** from "Export email (V2)".
8. Click **Save** (top right). The flow now runs for every new email. Leave the False branch empty.

The next Uber receipt appears in `Dropbox\Uber receipts` on your laptop, and the app imports it within
a minute while it's open. The app files imported emails into `Uber receipts\Imported` and deletes the
copies of personal trips and Uber promotions (the emails themselves stay in Outlook).

If saving the flow says Dropbox is blocked by a "data policy", Igloo's Power Platform settings don't allow
Dropbox. Use the download-and-drag route and ask IT whether Dropbox can be allowed.

## In the app

Uber receipts are filed into project folders like phone receipts: once Perk has read a receipt and its date
falls in one of your projects, its PDF moves to `Dropbox\Apps\Igloo Receipts\<project>` (or
`Dropbox\Uber receipts\<project>` if the phone app isn't set up), and to `Submitted` after submitting.

**Tools › Uber receipts…** shows the watched folder (default `Dropbox\Uber receipts`), a **Check now** button,
and what the last check found. A receipt whose email doesn't say which profile was used is imported with an
orange warning: remove it if it was personal.

Business vs personal is decided from the email itself, checked against real Igloo receipts: Uber puts the
profile name in front of the subject (`[Igloo Vision] Your Thursday afternoon trip with Uber` vs
`[Personal] …`), and business receipts say **Trip type: Business** or **Order type: Business**. Personal
receipts go to your work email too, so this filter matters. The PDF is named by the trip date printed on
the receipt, not the email's date, so receipts resent from the Uber app months later still get the right date. If Uber's wording changes, an admin can update the phrases in `company.json`:

```json
{"uber": {"business_markers": ["trip type business", "order type business", "igloo vision"],
          "personal_markers": ["trip type personal", "order type personal"],
          "payment_option": "Uber Business Account"}}
```
