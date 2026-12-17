CREATE EXTERNAL TABLE [ext].[Weather]
(
    [DateID] [int],
    [Rain] [float]
)
WITH (LOCATION = '/weather/', DATA_SOURCE = AzureStorage, FILE_FORMAT = TextFileFormat);

CREATE TABLE dbo.DailyFares WITH (DISTRIBUTION = ROUND_ROBIN) AS
SELECT t.DateID, SUM(t.FareAmount) AS fares FROM dbo.Trip t JOIN dbo.[Date] d ON d.DateID = t.DateID GROUP BY t.DateID;

CREATE SECURITY POLICY dbo.CityFilter
ADD FILTER PREDICATE dbo.fn_city(City) ON dbo.Geography WITH (STATE = ON);
