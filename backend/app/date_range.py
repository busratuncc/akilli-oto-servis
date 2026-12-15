from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import HTTPException

from app import scheduling


@dataclass(frozen=True)
class DateRange:
    start_date: date | None = None
    end_date: date | None = None

    def conditions(self, column):
        if self.start_date and self.start_date > date.min:
            yield column >= scheduling.local_day_start(self.start_date)
        if self.end_date and self.end_date < date.max:
            yield column < scheduling.local_day_start(self.end_date + timedelta(days=1))


def read_date_range(start_date: date | None = None, end_date: date | None = None) -> DateRange:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="Başlangıç tarihi bitiş tarihinden sonra olamaz")
    return DateRange(start_date, end_date)
