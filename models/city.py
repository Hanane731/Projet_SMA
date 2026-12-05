
class City:
    def __init__(self, name):
        self.name = name
        self.districts = []
        self.bins = []
        self.trucks = []
        self.depot = None

    def add_district(self, district):
        if district not in self.districts:
            self.districts.append(district)

    def add_bin(self, bin_object):
        self.bins.append(bin_object)

    def add_truck(self, truck):
        self.trucks.append(truck)

    def set_depot(self, depot):
        self.depot = depot
