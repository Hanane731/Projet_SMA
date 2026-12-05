
class Actuator:
    def __init__(self, actuator_id):
        self.actuator_id = actuator_id
        self.active = False

    def activate(self):
        self.active = True

    def deactivate(self):
        self.active = False

    def get_status(self):
        return self.active
