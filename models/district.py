
class District:
    def __init__(self, district_id, name):
        self.district_id = district_id
        self.name = name
        self.bins = []

    def add_bin(self, bin_object):
        if bin_object not in self.bins:
            self.bins.append(bin_object)

    def get_bins(self):
        return self.bins

    def __str__(self):
        return f"District {self.name} ({len(self.bins)} bins)"
