import { average, freezeTree, isPresent, round, roundDifference, sum } from '../core/numbers.js';
import { shiftDate } from '../core/dates.js';

export class ModelError extends Error {
  retryable = false;
}

export class JournalModel {
  #rules;
  #trimCharacters;

  get rules() {
    return this.#rules;
  }
  constructor(contract) {
    if (
      !contract ||
      contract.version !== 3 ||
      typeof contract.trim_characters !== 'string' ||
      contract.text_requires_unicode_scalars !== true
    )
      throw new ModelError('Reopen Lean Plan to load compatible calculation rules.');
    this.#rules = freezeTree(structuredClone(contract));
    this.#trimCharacters = new Set(this.#rules.trim_characters);
  }

  #trim(value) {
    let start = 0,
      end = value.length;
    while (start < end && this.#trimCharacters.has(value[start])) start++;
    while (end > start && this.#trimCharacters.has(value[end - 1])) end--;
    return value.slice(start, end);
  }

  #text(value, limit, error, required = false) {
    if (typeof value !== 'string' || [...value].length > limit) throw new ModelError(error);
    if (/[\uD800-\uDFFF]/u.test(value))
      throw new ModelError('Text contains an incomplete Unicode character.');
    const result = this.#trim(value);
    if (required && !result) throw new ModelError(error);
    return result;
  }

  normalizePatch(key, fields) {
    if (!fields || typeof fields !== 'object' || Array.isArray(fields))
      throw new ModelError('Invalid changes.');
    const settings = key === 'settings';
    const specs = settings ? this.rules.settings_fields : this.rules.entry_fields;
    const result = {};
    for (const [field, value] of Object.entries(fields)) {
      const spec = Object.hasOwn(specs, field) ? specs[field] : null;
      if (spec) {
        if (value === null || value === '') result[field] = null;
        else {
          if (
            typeof value === 'string' &&
            !new RegExp(this.rules.numeric_pattern).test(this.#trim(value).replace(',', '.'))
          ) {
            throw new ModelError(`${spec.label}: enter a number.`);
          }
          const parsed =
            typeof value === 'string' ? Number(this.#trim(value).replace(',', '.')) : value;
          if (
            typeof parsed !== 'number' ||
            !Number.isFinite(parsed) ||
            parsed < spec.minimum ||
            parsed > spec.maximum ||
            (spec.integer && !Number.isInteger(parsed))
          ) {
            throw new ModelError(
              `${spec.label}: enter a valid number between ${spec.minimum} and ${spec.maximum}.`,
            );
          }
          result[field] = parsed;
        }
      } else if ((field === 'name' && settings) || (field === 'note' && !settings)) {
        result[field] = this.#text(value, this.rules.text_limits[field], 'Text is too long.');
      } else if (field === 'sex' && settings) {
        if (![null, 'male', 'female'].includes(value))
          throw new ModelError('Invalid sex coefficient.');
        result[field] = value;
      } else if (field === 'onboarding_done' && settings && typeof value === 'boolean')
        result[field] = value;
      else throw new ModelError(`Unsupported editable field: ${field}`);
    }
    return result;
  }

  normalizeArchiveName(value) {
    return this.#text(
      value,
      this.rules.text_limits.archive_name,
      `Name this period (up to ${this.rules.text_limits.archive_name} characters).`,
      true,
    );
  }

  nutrition(row) {
    const macros = Object.keys(this.rules.macro_kcal).some((key) => isPresent(row[key]));
    const calculated = macros
      ? round(
          sum(
            Object.entries(this.rules.macro_kcal).map(([key, factor]) => (row[key] ?? 0) * factor),
          ),
        )
      : null;
    const manual = isPresent(row.calorie_override);
    return {
      calories: manual ? round(row.calorie_override) : calculated,
      calculated_calories: calculated,
      calories_source: manual ? 'manual' : macros ? 'macros' : null,
      tef: macros
        ? round(
            sum(
              Object.entries(this.rules.macro_tef).map(([key, factor]) => (row[key] ?? 0) * factor),
            ),
          )
        : null,
    };
  }

  hasData(row) {
    return (
      Object.keys(this.rules.entry_fields)
        .filter((key) => key !== 'training_met')
        .some((key) => isPresent(row[key])) || !!row.note
    );
  }

  calculate(row, settings, weight, weightDate, assumeEmptyIntake = false) {
    const nutrition = this.nutrition(row);
    const coefficients = this.rules.bmr;
    let bmr =
      weight != null &&
      settings.age != null &&
      settings.age >= 18 &&
      settings.height != null &&
      ['male', 'female'].includes(settings.sex)
        ? coefficients.weight * weight +
          coefficients.height * settings.height +
          coefficients.age * settings.age +
          coefficients[settings.sex]
        : null;
    if (bmr !== null && bmr <= 0) bmr = null;
    const met = row.training_met ?? this.rules.defaults.training_met;
    const trainingRules = this.rules.training;
    const training =
      isPresent(row.training_minutes) && weight != null
        ? (row.training_minutes *
            (met - trainingRules.resting_met) *
            trainingRules.oxygen *
            weight) /
          trainingRules.divisor
        : row.training_minutes === 0
          ? 0
          : null;
    const expenditure =
      bmr === null ? null : bmr + sum([training, row.steps_kcal, nutrition.tef].filter(isPresent));
    const intake = nutrition.calories ?? (assumeEmptyIntake ? 0 : null);
    return {
      ...row,
      ...nutrition,
      effective_weight: weight,
      weight_source_date: weightDate,
      bmr: round(bmr),
      bmr_formula: 'mifflin_st_jeor',
      training_kcal: round(training),
      training_met_used: met,
      tdee: round(expenditure),
      deficit: roundDifference(expenditure, intake),
      has_data: this.hasData(row),
    };
  }

  assertSnapshot(snapshot) {
    if (snapshot?.model?.id && snapshot.model.id !== this.rules.id) {
      throw new ModelError('Calculation rules changed. Reopen Lean Plan before saving.');
    }
    if (
      !snapshot ||
      typeof snapshot.today !== 'string' ||
      !Array.isArray(snapshot.entries) ||
      !snapshot.settings ||
      !snapshot.summary ||
      snapshot.read_only
    ) {
      throw new ModelError('The server returned an invalid active journal. Reopen Lean Plan.');
    }
    return snapshot;
  }

  project(input, jobs = new Map()) {
    const snapshot = structuredClone(this.assertSnapshot(input));
    const settings = { ...snapshot.settings };
    const rows = new Map(snapshot.entries.map((row) => [row.date, row]));
    for (const [key, job] of jobs) {
      const patch = Object.fromEntries(
        Object.entries(job.fields).map(([field, record]) => [field, record.value]),
      );
      if (key === 'settings') {
        Object.assign(settings, patch);
        settings.training_met ??= this.rules.defaults.training_met;
        if (Object.hasOwn(patch, 'training_met') && rows.has(snapshot.today)) {
          rows.set(snapshot.today, {
            ...rows.get(snapshot.today),
            training_met: settings.training_met,
          });
        }
      } else {
        const day = key.slice(6);
        const empty = Object.fromEntries(
          [...Object.keys(this.rules.entry_fields), 'note'].map((field) => [
            field,
            field === 'note' ? '' : null,
          ]),
        );
        const existing = rows.get(day) || empty;
        const currentMet = rows.has(day) ? existing.training_met : settings.training_met;
        const met = Object.hasOwn(patch, 'training_met')
          ? (patch.training_met ?? settings.training_met)
          : currentMet;
        const desired = { ...patch };
        if (Object.hasOwn(patch, 'training_met')) desired.training_met = met;
        if (
          !Object.entries(desired).some(
            ([field, value]) => (existing[field] ?? (field === 'note' ? '' : null)) !== value,
          )
        )
          continue;
        rows.set(day, {
          ...existing,
          ...patch,
          date: day,
          entered_late: !!existing.entered_late || day < snapshot.today,
          first_recorded_on: existing.first_recorded_on || snapshot.today,
          training_met: met,
        });
      }
    }
    let weight = snapshot.baseline?.weight ?? null;
    let weightDate = snapshot.baseline?.date ?? null;
    const entries = [...rows.values()]
      .filter((row) => row.date <= snapshot.today)
      .sort((a, b) => a.date.localeCompare(b.date))
      .map((row) => {
        if (row.weight != null) {
          weight = row.weight;
          weightDate = row.date;
        }
        return this.calculate(row, settings, weight, weightDate, row.date === snapshot.today);
      });
    const weights = entries.filter((row) => row.weight != null);
    let first = 0;
    let last = 0;
    for (const row of entries) {
      while (last < weights.length && weights[last].date <= row.date) last++;
      const cutoff = shiftDate(row.date, -6);
      while (first < last && weights[first].date < cutoff) first++;
      const sample = weights.slice(first, last).map((item) => item.weight);
      row.weight_average = round(average(sample));
      row.weight_average_samples = sample.length;
    }
    const calories = entries.map((row) => row.calories).filter(isPresent);
    const balances = entries
      .filter((row) => row.has_data)
      .map((row) => row.deficit)
      .filter(isPresent);
    const recentStart = shiftDate(snapshot.today, -6);
    const previousStart = shiftDate(snapshot.today, -13);
    const recent = weights.filter((row) => row.date >= recentStart).map((row) => row.weight);
    const previous = weights
      .filter((row) => row.date >= previousStart && row.date < recentStart)
      .map((row) => row.weight);
    const recentAverage = average(recent);
    const previousAverage = average(previous);
    const start = snapshot.baseline?.weight ?? weights[0]?.weight ?? null;
    const latest = weights.at(-1)?.weight ?? snapshot.baseline?.weight ?? null;
    const goal = settings.goal_weight;
    let goalProgress = null;
    if (start != null && goal != null)
      goalProgress =
        start === goal
          ? latest === goal
            ? 100
            : 0
          : Math.max(0, Math.min(100, (100 * (latest - start)) / (goal - start)));
    const recorded = new Set(
      entries
        .filter(
          (row) =>
            row.weight != null ||
            ['protein', 'fat', 'carbs', 'calorie_override'].some((key) => row[key] != null),
        )
        .map((row) => row.date),
    );
    let cursor = recorded.has(snapshot.today) ? snapshot.today : shiftDate(snapshot.today, -1);
    let streak = 0;
    while (recorded.has(cursor)) {
      streak++;
      cursor = shiftDate(cursor, -1);
    }
    return freezeTree({
      ...snapshot,
      settings,
      entries,
      today_stats:
        entries.find((row) => row.date === snapshot.today) ||
        this.calculate({ date: snapshot.today }, settings, weight, weightDate, true),
      summary: {
        ...snapshot.summary,
        entry_count: entries.filter((row) => row.has_data).length,
        weight_count: weights.length,
        latest_weight: latest,
        latest_weight_date: weights.at(-1)?.date ?? snapshot.baseline?.date ?? null,
        start_weight: start,
        start_date: snapshot.baseline?.date ?? weights[0]?.date ?? null,
        weight_change:
          weights.length && (weights.length > 1 || snapshot.baseline?.weight != null)
            ? roundDifference(latest, start)
            : null,
        average_calories: round(average(calories)),
        calorie_count: calories.length,
        total_deficit: balances.length ? round(sum(balances)) : null,
        deficit_days: balances.length,
        streak,
        recent_average: round(recentAverage),
        previous_average: round(previousAverage),
        recent_samples: recent.length,
        previous_samples: previous.length,
        trend_change: roundDifference(recentAverage, previousAverage),
        goal_progress: round(goalProgress),
      },
    });
  }
}
