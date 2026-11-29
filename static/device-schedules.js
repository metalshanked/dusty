const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function scheduleLabel(job) {
  return job.weekly ? job.weekly.time + " · " + job.weekly.days.map(day => weekdays[day]).join(", ") : job.cron;
}

export function renderDeviceSchedules(root, jobs, save) {
  root.replaceChildren();
  if (!jobs.length) root.textContent = "No standalone schedules on this vacuum.";
  for (let job of jobs) {
    const form = document.createElement("form");
    form.className = "job-form";
    const title = document.createElement("h3");
    title.textContent = scheduleLabel(job);
    form.append(title);
    function field(text, type, value) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = type;
      if (type === "checkbox") {
        input.checked = value;
        label.append(input, " " + text);
      } else {
        input.value = value;
        input.required = true;
        label.className = "form-field";
        label.append(text, input);
      }
      return {label, input};
    }
    const enabled = field("Schedule enabled", "checkbox", job.enabled);
    form.append(enabled.label);
    let time, days;
    if (job.weekly) {
      time = field("Local start time", "time", job.weekly.time);
      form.append(time.label);
      const group = document.createElement("fieldset");
      group.className = "job-days";
      const legend = document.createElement("legend");
      legend.textContent = "Repeat on";
      group.append(legend);
      days = weekdays.map((day, index) => {
        const item = field(day, "checkbox", job.weekly.days.includes(index));
        group.append(item.label);
        return item.input;
      });
      form.append(group);
    }
    const button = document.createElement("button");
    button.className = "btn-small-primary";
    button.textContent = "Save schedule";
    form.append(button);
    form.onsubmit = async event => {
      event.preventDefault();
      const body = {enabled:enabled.input.checked, revision:job.revision};
      if (time) {
        body.time = time.input.value;
        body.days = days.flatMap((day, index) => day.checked ? [index] : []);
        if (!body.days.length) {
          days[0].setCustomValidity("Choose at least one weekday.");
          days[0].reportValidity();
          days[0].setCustomValidity("");
          return;
        }
      }
      const updated = await save(job.id, body, form);
      if (updated) {
        job = updated;
        title.textContent = scheduleLabel(job);
      }
    };
    root.append(form);
  }
}
