CREATE TABLE [dbo].[Trip]
(
    [DateID] int NOT NULL,
    [PickupGeographyID] int NULL,
    [DropoffGeographyID] int NULL,
    [FareAmount] [money] NULL,
    [PassengerEmail] [nvarchar](200) MASKED WITH (FUNCTION = 'email()') NULL
)
WITH
(
    DISTRIBUTION = HASH ( [DateID] ),
    CLUSTERED COLUMNSTORE INDEX
);
