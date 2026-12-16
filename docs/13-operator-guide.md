# 13 – Operator guide

For the person at the workstation. Sign in with the account you were given. The name on the screen is the name stored on every action.

The pictures are from the end-to-end check. The product is the example product Widget A100, operation Final assembly, at the example workstation Cell 1 (ST-01). Job numbers in the pictures are example numbers used for that check, not a live order. A site's own job numbers look like `J-24017`.

A physical barcode scanner was not plugged in for this check. The check typed the job number and pressed Enter, which is what a USB keyboard scanner sends. Treat a scanner on the line as not yet tried.

## Before the first job

A supervisor or administrator chooses the workstation on that tablet. It stays chosen after a refresh and after the next person signs in. An operator does not see **Change workstation**.

![Workstation chosen on the operator screen](images/operator/m1a-workstation.png)

If the tablet says "Ask a supervisor to choose the workstation on this device", ask a supervisor. They sign in on that tablet and press **Change workstation**, or they clear the browser's saved data for this site and choose again. There is no device list on the server. See [08 §2.5](08-admin-configuration-guide.md#25-raspberry-pi-5-on-the-site-network--implemented).

## Select a job

The scan field is the main entry. Type a job number, an item number, an item barcode, or an order number, and press **Find job**. A USB scanner does the same thing: it types the code and sends Enter.

A job number that already exists opens that job. It does not start. Press the large **Start** button to begin it.

A code that is an item or an order opens a short create step. A single-unit item shows quantity 1. A batch item opens a quantity pad; enter the planned quantity. Press **Create and start**, or **Create and add** to put the job on **My schedule** without starting. When the code is an order, the job is linked to that order.

If the code matches nothing, the screen says so. Search the catalogue, pick the product, set the quantity on the pad, and press **Create and start** or **Create and add**.

Scanning the same item or order again, while that job is still open, selects the job and does not create another. The screen says the scan already has an open job.

You can also tap the job in the list, or use **Search jobs**. The list is grouped into **Active**, **Suspended**, and **Completed**. Active means not started or in progress, including a job with downtime in progress. Each row shows the job number, product, operation, workstation, planned quantity, processed quantity, remaining quantity, and status. With an assembly area, the groups show that area. A workstation with no assembly area shows the jobs assigned to it.

Search asks the server and includes suspended and completed jobs. Each group shows 50 jobs at a time. **Next** and **Previous** load another page. The exact job number still finds that job.

A suspended job stays in the list. **Start** on that same job resumes it. The quantity already recorded stays with it. A completed job stays in the list and opens read-only. Its history and quality stay visible. Record output, report downtime, scrap, rework, suspend, and complete are not offered, and the job cannot be reopened.

## Your schedule

**My schedule** splits **Active** jobs (your list for today or for the shift day while that shift is still open) and **History** (finished jobs you had on the list). Nothing builds or reorders the active list for you.

**Add** on a job, **Add to schedule** after a scan of a job that already exists, and **Create and add** for an item or an order each put that job on the list in one action. Adding does not start the job and does not change its status. **Create and start** is still there when you want to start immediately.

**Open** selects the job. **Start next** starts the first job on the list that is not finished and is not already running here. If another job is running, the screen asks before switching, the same way **Start** does. Joining your shift still happens when you open or start a job.

The list stays on this workstation after a refresh. It is the list for today, or for the day your confirmed shift started when that shift is still open, including a shift that runs past midnight. A finished job is marked **Done**. **Remove** takes it off the list. Removing it does not change the job.

The running job screen does not show the list. Before a job is started here, **Add to my schedule** is next to **Start**.

![A selected job that has not been started](images/operator/m1a-job-selected.png)

## The work screen

While a job is running, the screen uses a **single-screen cockpit**: swipe horizontally (or use the dots along the bottom) to move between the work actions, performance and OEE, quality figures, event history, and **Location Chat**. Location Chat is for short messages and a lightweight fault photo at this workstation. It does not replace production events.

The large buttons on the work panel are **Record output**, **Report downtime**, **Record scrap** and **Record rework**. **Suspend job** and **Complete job** sit below a line. They are smaller, because they end the work rather than record it. **Switch job** is with them.

Between those buttons and the line, **Hour-by-hour** lists each hour of the current shift. If no shift is open, it lists the hours since this job started. The current hour is at the top, on the same 24-hour clock as the events list. Each row is the good pieces recorded in that hour. When an approved standard exists, the row also shows how many pieces that hour's elapsed time calls for at the standard pace, and the bar is green at or above that pace, amber from about 80 percent, and red below that. With no approved standard the row shows the count only. A small mark appears when that hour has downtime or scrap. The numbers come from the events already recorded.

**Start** begins the job. The screen says Running and shows recorded time for the job: session elapsed, recorded interruption, and net productive time. Suspended time and time when the job is not running are not included. When you pick an operator-selectable **unplanned** downtime reason, the pause counts immediately against Availability and True OEE. Pauses with no reason or that are still unverified are excluded from operating time and are shown separately. They are not treated as 0% Availability.

Two good counts sit on that screen and they count different things. **Job progress** counts the parts that finish the plan, with scrap left out; a reworked part is not lost, counting once it is accepted (on Good by Default a part is good until it is scrapped, so rework still waiting stays in). The line under the boards, beside **Suspend** and **Complete**, is the quality ledger for the job: first-pass good, scrap and rework as recorded on the Quality tab. On Good by Default those three add up to processed, because first-pass good there is processed minus scrap minus successfully reworked. Parts accepted after rework are therefore not in first-pass good, which is why the ledger figure is the smaller one on a job with rework. On explicit confirmation the ledger figure is first-pass accepted, and units still unclassified are in neither it nor scrap. Hover either figure to read what it includes.

![A job that is running](images/operator/m1a-running.png)

The job list can include other open jobs in this assembly area. That is the same optional grouping a supervisor calls an assembly cell in the records. A workstation with no assembly area still works. Nothing new is created to fill a gap.

## Report downtime

**Report downtime** is the interruption. It uses the same record as the old pause. There is no second downtime record, and availability is not calculated from it. The button asks why. You only see reasons a supervisor has marked for operators, for example "Waiting for material". You do not see reasons that are not for operators, such as a planned briefing. **Skip for now** leaves the reason unset. You can choose a reason once. After that it stays.

![Downtime reasons an operator can choose](images/operator/m1a-downtime-reason.png)

While downtime is in progress the screen says **Downtime in progress**, the reason or that none is recorded yet, the current duration, and **Resume production**. Until you choose a reason, the pause stays unverified for OEE.

![Downtime in progress](images/operator/m1a-downtime.png)

**Resume production** continues the same job. The screen then shows how long that recorded interruption was. **History** lists the downtime report, the reason and the resume. It cannot be edited.

## Record output

**Record output** opens a count. It shows the plan, what is already recorded, the number you enter, and the expected new total.

**Add units** means "I have completed this many more." **Total so far** means "I have completed this many altogether."

Adding 5, then setting the total so far to 12, records 12 in total. The second entry counts the 7 that were not in the first entry. It does not count 5 and then 12 on top. The expected total is what will be stored. Saving does not add the entered number on top of that total.

A total that is not higher than what is already recorded is refused. An empty number is refused. Zero added units is refused. Going above the plan asks you to confirm before anything is saved.

On a single-unit job, **+1** records one unit. The fourth unit on a job planned for 3 asks you to confirm.

![Progress after output was saved](images/operator/m1a-quantity.png)

## Scrap and rework

**Record scrap** and **Record rework** are on the work screen. Scrap needs a reason and asks you to confirm. Neither one increases the processed quantity.

New jobs default to **Good by Default**: recorded output is good unless you report scrap or **Record rework** (already reworked and accepted). Use **Record scrap** and **Record rework** on the Work tab; the Quality tab shows the figures.

Jobs created under **explicit confirmation** still need first-pass accepted on the Quality tab. Record rework there means the units need rework; it does not mark other units good. Unclassified units are not good. The Quality tab names which policy the job uses.

**Quality** stays for the figures: processed, first-pass accepted, final accepted, scrap, rework, unclassified, and the rates. Unclassified units are not good. First-pass accepted, rework accepted and rework scrap stay on that tab. A finished job shows the figures and does not offer new records.

![Recording scrap from the work screen](images/operator/m1a-scrap.png)

## Report downtime or suspend the job

Use **Report downtime** when the job stays at this workstation and production has stopped. The job stays current. Choose a downtime reason, or skip it and choose once later. **Resume production** continues that same session. The stored record is still a pause. It is not a suspension.

Use **Suspend job** when this job should leave the workstation and stay unfinished. The screen shows the job number and the processed quantity, and it asks for a reason before anything is saved. Cancelling sends nothing. Confirming ends the session and frees the workstation. The job is not completed, and it is not copied. The processed quantity, the downtime already recorded, and the quality already recorded stay on this job.

The reason is one an administrator has allowed, for example "Awaiting components", "Workstation unavailable", "Shift handover", "Work reassigned", or "Other". A missing or unknown reason is refused.

Suspension does not mark the time as scheduled non-production. It does not remove scheduled time from future Availability. Availability is not calculated from a suspension, and the reason is not a confirmed availability loss.

**Start** on that same job resumes it. Search still finds the job number. Do not create another job for the same work. The quantity does not go back to zero.

If another job is running or downtime is in progress at this workstation, starting a different job asks first. The screen names the job that will be suspended. Confirming suspends that job and starts the new one together. That switch does not ask for the suspend reason. Only one job is current at the workstation.

**Complete job** shows the plan, what is already processed, any additional quantity you type, and the expected final processed quantity. Leaving the additional quantity blank keeps what is already recorded. It does not remove output.

Below the plan, type a reason. The job is marked completed short. The plan stays the same. For example, 12 of 20 with the reason "Material ran out".

Above the plan, confirm the warning. The job is marked completed over plan. The plan stays the same.

A job with nothing recorded cannot be completed from this screen. A finished job says it cannot be changed here. Record output, report downtime, scrap, rework, suspend and complete are not offered again.

![Completing below the plan](images/operator/m1a-complete.png)

## History

**History** lists what happened, in plain words: who, the workstation, the downtime reason, quantities added or the total so far, a suspension and its reason, and completion. It cannot be edited.

![History of the finished job](images/operator/m1a-history.png)

## If the network fails

The action stays on the tablet. A banner says how many actions are waiting. **Try again** sends that same action again. It is not a new action, and it does not invent a quantity.

If your sign-in has ended, sign in as yourself and the waiting action is sent. If someone else signs in, their screen says the waiting action was dropped and was not sent.

Signing out does not stop the job. Restarting the system does not change the job or the quantity already saved.

## Quality detail

Open the job and press **Quality** after at least one unit has been processed. Until then, the tab says that nothing is counted as good. While downtime is in progress the figures are still there. After the job is finished the figures stay, and the tab does not offer a new record.

On explicit confirmation, the tab shows processed, first-pass accepted, final accepted, scrap, rework required, rework accepted, unclassified, rework still waiting, and unresolved. It also shows first-pass yield, final yield, scrap rate and rework rate as "N of D", or "Not available" when the server did not return a rate. Unclassified units are not good. Rework still waiting is not accepted and is not scrap. Completing a job does not change those figures.

On Good by Default, the same tab shows processed, first-pass good, final good, scrap, and successfully reworked, and it names that policy. First-pass good is the recorded output that was not scrapped and not successfully reworked. Final good is the recorded output that was not scrapped. Those figures are not a separate first-pass accepted record.

**First-pass accepted**, **Rework accepted** and **Rework scrap** stay on the explicit-confirmation tab. **Record scrap** and **Record rework** are on the work screen, so they are not repeated here. Quantity uses the number pad. Rework scrap needs a reason and a confirmation. First-pass accepted does not ask for a reason. A Good by Default job does not offer those three confirmation buttons. Record rework on the work screen asks for a rework reason.

A quality record does not increase the processed quantity. It cannot be edited or deleted. There is no correction on this screen. If a record was wrong, leave it and tell a supervisor. The waiting banner works the same way as for production: **Try again** sends the same record again and does not create a second one.

A supervisor or administrator opens **Dashboard**, then **Quality**, for the totals across jobs. The filters are workstation, job number, product, operation, reason and a date range. A reporting sign-in cannot open that summary. The live overview at **Dashboard** (`/dashboard`) lists zones and workstations for the current period. Zone chips next to the status chips limit that board, and the same choice is kept in the address bar as `?zones=` so it can be opened again on an Andon screen. Below the cards, scrap, rework, and downtime are Pareto charts for that period.

## Your shift

Signing in does not start a shift. The screen shows the shift the workstation calendar suggests. **Start my shift** confirms that shift. You cannot **Start** or resume a job until the shift is open on this workstation. If the calendar is missing, in conflict, or has a gap, the screen says so and does not invent a shift.

![Suggested shift and Start my shift](images/operator/shift-start.png)

After **Start my shift**, the compact shift bar shows the signing operator's name and the confirmed shift. Starting or selecting a job joins it, including a job created from a scan. There is no extra join step. Target Learning then counts a later quantity confirmation. While Learning mode is active, the bar shows how many valid observations are in out of 10, and it names the staffing. Labour minutes are not shown.

![A joined job in Learning mode](images/operator/shift-joined-learning.png)

**End my shift / Handover** records the end and leaves the job open for the next operator, who starts their own shift and joins the same job. Signing out does not end the shift, does not finish the job, and does not record downtime.

![Handover leaves the job open](images/operator/shift-handover.png)

If the job is running and nobody has joined it, the screen says the production is unattended. A period that needs reconciliation is labelled in words.

## Run performance and True OEE

On a running job, the **Run** panel shows True OEE, Availability, Performance, Quality, progress, **ETA at standard**, and **ETA at current pace**. Use **Run** versus **Shift** to switch the KPI scope. **Hourly OEE** is a strip of recent hour buckets when the calendar allows. Compact bars summarise productive time, downtime, and scrap loss for the chosen scope.

If the shift calendar, an approved standard, or valid quality is missing, that figure says not available. It does not say 0% or 100%. Target Learning's rolling time is not a standard until version 1 exists: at **10** valid observations the first standard **auto-activates** (policy `AUTO`), and **ETA at standard** can then use it. Later recalibrations need a supervisor approval; nothing on this screen approves those. Costs and labour minutes stay off this screen. Operator-coded unplanned downtime counts against Availability immediately. Pauses that are still unverified are listed separately and are not subtracted from operating time.

While a standard is active, the Target Learning progress bar is hidden on the work screen.

## What this screen does not do

The operator screen does not show labour minutes or costs. It does not turn a missing calendar, standard, or quality result into 0% or 100%. The name in the top bar is the product name. It is not a calculated figure.

Also not on this screen: changing the planned quantity, sensors, two jobs running at once, or a way to correct a quality record. A scan of a job number selects it and does not start it. A scan of an item or an order can create a job and start it. **My schedule** is not built automatically, and it does not start, suspend, or complete a job by itself.

Supervisors create jobs, products, workstations and pause reasons as described in [08](08-admin-configuration-guide.md).

## Mentioning someone in location chat

In the Chat tab, type @ and the first letters of a person's name, then pick them from the list (or press Enter for the first match). They get a notification in the bell at the top of the screen. Opening it shows that workstation's chat with your message highlighted. Mentioning yourself does nothing, and editing a note never notifies the same person twice.
