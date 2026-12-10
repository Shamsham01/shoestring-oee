# 13 – Operator guide

For the person at the workstation. Sign in with the account you were given. The name on the screen is the name stored on every action.

The pictures are from the end-to-end check. The product is the example product Widget A100, operation Final assembly, at the example workstation Cell 1 (ST-01). Job numbers in the pictures are example numbers used for that check, not a live order. A site's own job numbers look like `J-24017`.

A physical barcode scanner was not plugged in for this check. The check typed the job number and pressed Enter, which is what a USB keyboard scanner sends. Treat a scanner on the line as not yet tried.

## Before the first job

A supervisor or administrator chooses the workstation on that tablet. It stays chosen after a refresh and after the next person signs in. An operator does not see **Change workstation**.

![Workstation chosen on the operator screen](images/operator/workstation.png)

If the tablet says "Ask a supervisor to choose the workstation on this device", ask a supervisor. They sign in on that tablet and press **Change workstation**, or they clear the browser's saved data for this site and choose again. There is no device list on the server. See [08 §2.5](08-admin-configuration-guide.md#25-raspberry-pi-5-on-the-site-network--implemented).

## Select a job

Open **Job number or scan**, type the job number, and press Enter. A USB scanner does the same thing: it types the number and sends Enter. The job opens. It does not start.

You can also tap the job in the list, or use **Search jobs**. Search shows the first 50 matches and tells you when there are more. The exact job number still finds that job.

![A selected job that has not been started](images/operator/job-selected.png)

An unknown number shows "Unknown job." Nothing is started.

## Start, pause, resume

**Start** begins the job. The screen says Running and shows recorded time for the job: session elapsed, recorded interruption, and net productive time. Suspended time and time when the job is not running are not included. A recorded interruption is not a confirmed availability loss. Its classification stays unverified. The screen does not show official availability.

![A job that is running](images/operator/running.png)

**Pause** is the interruption. There is no separate downtime button. Pause asks why. You only see reasons a supervisor has marked for operators, for example "Waiting for material". You do not see reasons that are not for operators, such as a planned briefing. **Skip for now** leaves the reason unset. You can choose a reason once. After that it stays. While the job is paused the screen shows that status, the reason or that none is recorded yet, how long this interruption has run, and **Resume**. The classification stays unverified.

![Pause reasons an operator can choose](images/operator/pause-reason.png)

**Resume** continues the same job. The screen then shows how long that recorded interruption was. **History** lists the pause, the reason and the resume. It cannot be edited.

## Quantity

**Record quantity** then **Add units** is for units you have just finished. **Total so far** is for a count you can read off, such as a counter. Type the number on the pad and press **Save quantity**.

Adding 5, then setting the total so far to 12, records 12 in total. The second entry counts the 7 that were not in the first entry. It does not count 5 and then 12 on top.

A total that is not higher than what is already recorded is refused. An empty number is refused. Zero added units is refused. Going above the plan asks you to confirm before anything is saved.

On a single-unit job, **+1** records one unit. The fourth unit on a job planned for 3 asks you to confirm.

![Progress after a quantity was saved](images/operator/quantity.png)

## Switch jobs

If another job is running or paused at this workstation, starting a different job asks first. The screen names the job that will be suspended. Confirming suspends that job and starts the new one together. You can start the suspended job again later. It is still open. History shows both.

Only one job is current at the workstation.

## Finish

**Complete** shows the quantity recorded. Below the plan, type a reason. The job is marked completed short. The plan stays the same. For example, 12 of 20 with the reason "Material ran out".

Above the plan, confirm the warning. The job is marked completed over plan. The plan stays the same.

A job with nothing recorded cannot be completed from this screen. A finished job says it cannot be changed here. Start, quantity and complete are not offered again.

![Completing below the plan](images/operator/complete.png)

## History

**History** lists what happened, in plain words: who, the workstation, the pause reason, quantities added or the total so far, a suspension, and completion. It cannot be edited.

![History of the finished job](images/operator/history.png)

## If the network fails

The action stays on the tablet. A banner says how many actions are waiting. **Try again** sends that same action again. It is not a new action, and it does not invent a quantity.

If your sign-in has ended, sign in as yourself and the waiting action is sent. If someone else signs in, their screen says the waiting action was dropped and was not sent.

Signing out does not stop the job. Restarting the system does not change the job or the quantity already saved.

## Quality

Open the job and press **Quality**. This is available after at least one unit has been processed, including while the job is paused or after it is completed. Until then, the tab says that nothing is counted as good.

The tab shows processed, first-pass accepted, final accepted, scrap, rework required, rework accepted, unclassified, rework still waiting, and unresolved. It also shows first-pass yield, final yield, scrap rate and rework rate as "N of D", or "Not available" when the server did not return a rate. Unclassified units are not good. Rework still waiting is not accepted and is not scrap. Completing a job does not change those figures.

The buttons are **First-pass accepted**, **Scrap**, **Rework required**, **Rework accepted** and **Rework scrap**. Quantity uses the number pad. Scrap, rework required and rework scrap need a reason from the list a supervisor configured. Scrap and rework scrap also ask you to confirm before anything is saved. First-pass accepted does not ask for a reason.

A quality record does not increase the processed quantity. It cannot be edited or deleted. There is no correction on this screen. If a record was wrong, leave it and tell a supervisor. The waiting banner works the same way as for production: **Try again** sends the same record again and does not create a second one.

A supervisor or administrator opens **Dashboard**, then **Quality**, for the totals across jobs. The filters are workstation, job number, product, operation, reason and a date range. A reporting sign-in cannot open that summary.

## What this screen does not do

The operator screen does not show OEE, an ETA, a learned target, or a split of time. The name in the top bar is the product name. It is not a calculated figure.

Also not on this screen: creating a job, changing the planned quantity, sensors, shifts, more than one person on a job, two jobs running at once, or a way to correct a quality record. Scan does not start a job. Those are later work, or they are done by a supervisor elsewhere.

Supervisors create jobs, products, workstations and pause reasons as described in [08](08-admin-configuration-guide.md).
